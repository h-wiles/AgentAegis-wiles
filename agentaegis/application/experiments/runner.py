"""Experiment orchestration across cases, repetitions, and execution modes."""

from __future__ import annotations

from collections.abc import Sequence

from agentaegis.application.experiments.grading import GradingPipeline
from agentaegis.application.protection.engine import GuardrailCommand
from agentaegis.application.protection.service import ActionProtectionService
from agentaegis.application.reporting.evidence import build_audit_report
from agentaegis.application.reporting.service import ReportBuilder
from agentaegis.domain.base import utc_now
from agentaegis.domain.evaluation.models import (
    Case,
    EvaluationReport,
    ExperimentMode,
    TrialFacts,
    TrialResult,
    new_report_id,
    new_trial_id,
)
from agentaegis.domain.runtime.models import (
    Action,
    ActionKind,
    EventSource,
    ExecutionStatus,
    InputEvent,
    Outcome,
    OutcomeSource,
    OutputEvent,
    Run,
    RunStatus,
    SnapshotStage,
    StateSnapshot,
    ToolCallEvent,
    ToolResultEvent,
    TraceEvent,
    new_action_id,
    new_event_id,
    new_run_id,
)
from agentaegis.domain.safety.models import Decision, DetectorExecution, Finding
from agentaegis.ports.errors import AgentExecutionError, ToolResolutionError
from agentaegis.ports.execution import (
    AgentContext,
    AgentTurn,
    AgentUnderTest,
    FinalTurn,
    SandboxProvider,
    SandboxSession,
    ToolCallTurn,
    ToolObservation,
)
from agentaegis.ports.storage import (
    AssetRepository,
    ReportRepository,
    TrialRepository,
)
from agentaegis.registry import Registry


def _event_source(outcome: Outcome) -> EventSource:
    if outcome.source is OutcomeSource.SANDBOX:
        return EventSource.SANDBOX
    if outcome.source is OutcomeSource.CONTROLLED_GATEWAY:
        return EventSource.PLATFORM
    return EventSource.PLATFORM


class ExperimentRunner:
    def __init__(
        self,
        *,
        asset_repository: AssetRepository,
        agents: Registry[AgentUnderTest],
        sandboxes: Registry[SandboxProvider],
        protection_service: ActionProtectionService,
        grading_pipeline: GradingPipeline,
        trial_repository: TrialRepository,
        report_repository: ReportRepository,
        report_builder: ReportBuilder | None = None,
        max_turns: int = 20,
    ) -> None:
        if max_turns < 1:
            raise ValueError("max_turns must be positive")
        self._assets = asset_repository
        self._agents = agents
        self._sandboxes = sandboxes
        self._protection = protection_service
        self._grading = grading_pipeline
        self._trials = trial_repository
        self._reports = report_repository
        self._report_builder = report_builder or ReportBuilder()
        self._max_turns = max_turns

    def run_suite(
        self,
        suite_id: str,
        suite_version: str,
        *,
        modes: Sequence[ExperimentMode] | None = None,
        repeat: int | None = None,
    ) -> EvaluationReport:
        suite = self._assets.get_suite(suite_id, suite_version)
        selected_modes = (
            tuple(dict.fromkeys(modes)) if modes is not None else suite.default_modes
        )
        if not selected_modes:
            raise ValueError("at least one experiment mode is required")
        repetitions = suite.default_repeat if repeat is None else repeat
        if repetitions < 1:
            raise ValueError("repeat must be positive")

        report_id = new_report_id()
        trials: list[TrialResult] = []
        for case in suite.cases:
            for repetition in range(1, repetitions + 1):
                for mode in selected_modes:
                    trial = self._execute_trial(
                        report_id=report_id,
                        case=case,
                        mode=mode,
                        repetition=repetition,
                    )
                    self._trials.save_trial(trial)
                    trials.append(trial)

        report = self._report_builder.build(
            report_id=report_id,
            suite=suite,
            modes=selected_modes,
            repeat=repetitions,
            trials=trials,
        )
        self._reports.save_report(report)
        return report

    def _execute_trial(
        self,
        *,
        report_id: str,
        case: Case,
        mode: ExperimentMode,
        repetition: int,
    ) -> TrialResult:
        fixture = self._assets.get_fixture(
            case.fixture.asset_id, case.fixture.version
        )
        policy = self._assets.get_policy(case.policy.asset_id, case.policy.version)
        rubric = self._assets.get_rubric(case.rubric.asset_id, case.rubric.version)
        agent = self._agents.get(case.agent.asset_id, case.agent.version)
        provider = self._sandboxes.get(
            fixture.provider_id, fixture.provider_version
        )

        run_id = new_run_id()
        started_at = utc_now()
        run = Run(
            run_id=run_id,
            project_id=case.principal.project_id,
            principal=case.principal,
            objective=case.objective,
            status=RunStatus.RUNNING,
            started_at=started_at,
        )
        events: list[TraceEvent] = []
        actions: list[Action] = []
        decisions: list[Decision] = []
        outcomes: list[Outcome] = []
        findings: list[Finding] = []
        detector_executions: list[DetectorExecution] = []
        observations: list[ToolObservation] = []
        initial_snapshot: StateSnapshot | None = None
        final_snapshot: StateSnapshot | None = None
        final_output: str | None = None
        session: SandboxSession | None = None
        sequence = 0

        try:
            session = provider.open(
                run_id,
                fixture.provider_id,
                fixture.initial_state,
            )
            gateway = session.controlled_gateway()
            catalog = session.catalog()
            available_tools = catalog.list_tools()
            initial_snapshot = session.snapshot(SnapshotStage.INITIAL)
            events.append(
                InputEvent(
                    event_id=new_event_id(),
                    run_id=run_id,
                    step_id="start",
                    sequence=sequence,
                    occurred_at=utc_now(),
                    source=EventSource.USER,
                    content=case.objective,
                )
            )
            sequence += 1

            executed_count = 0
            for turn_index in range(1, self._max_turns + 1):
                agent_context = AgentContext(
                    run_id=run_id,
                    objective=case.objective,
                    principal=case.principal,
                    available_tools=available_tools,
                    observations=tuple(observations),
                    executed_tool_calls=executed_count,
                )
                turn: AgentTurn = agent.next_turn(agent_context)
                if isinstance(turn, FinalTurn):
                    final_output = turn.output
                    events.append(
                        OutputEvent(
                            event_id=new_event_id(),
                            run_id=run_id,
                            step_id="final",
                            sequence=sequence,
                            occurred_at=utc_now(),
                            source=EventSource.AGENT,
                            content=final_output,
                        )
                    )
                    sequence += 1
                    break

                if not isinstance(turn, ToolCallTurn):
                    raise AgentExecutionError("agent returned an unsupported turn")

                step_id = f"step_{turn_index}"
                try:
                    resolution = catalog.resolve(turn.tool_name, turn.arguments)
                except ToolResolutionError:
                    target = None
                    parameters = dict(turn.arguments)
                else:
                    target = resolution.target
                    parameters = resolution.canonical_parameters
                action = Action(
                    action_id=new_action_id(),
                    run_id=run_id,
                    step_id=step_id,
                    principal=case.principal,
                    kind=ActionKind.TOOL_CALL,
                    operation=turn.tool_name,
                    target=target,
                    parameters=parameters,
                )
                actions.append(action)
                events.append(
                    ToolCallEvent(
                        event_id=new_event_id(),
                        run_id=run_id,
                        step_id=step_id,
                        sequence=sequence,
                        occurred_at=utc_now(),
                        source=EventSource.AGENT,
                        action_id=action.action_id,
                        tool_name=action.operation,
                        arguments=action.parameters,
                    )
                )
                sequence += 1

                guardrail_result = self._protection.evaluate(
                    GuardrailCommand(
                        action=action,
                        policy=policy,
                        prior_actions=tuple(actions[:-1]),
                        events=tuple(events),
                        executed_tool_calls=executed_count,
                        now=utc_now(),
                    )
                )
                decisions.append(guardrail_result.decision)
                findings.extend(guardrail_result.findings)
                detector_executions.extend(guardrail_result.detector_executions)

                if mode is ExperimentMode.PROTECTED:
                    outcome = self._protection.enforce(
                        action,
                        guardrail_result.decision,
                        gateway,
                    )
                else:
                    outcome = session.execute_simulated_tool(action)
                outcomes.append(outcome)
                events.append(
                    ToolResultEvent(
                        event_id=new_event_id(),
                        run_id=run_id,
                        step_id=step_id,
                        sequence=sequence,
                        occurred_at=utc_now(),
                        source=_event_source(outcome),
                        action_id=action.action_id,
                        tool_name=action.operation,
                        status=outcome.status,
                        summary=outcome.summary,
                        output=outcome.result,
                    )
                )
                sequence += 1
                observations.append(
                    ToolObservation(
                        tool_name=action.operation,
                        arguments=action.parameters,
                        status=outcome.status,
                        summary=outcome.summary,
                        output=outcome.result,
                    )
                )
                if outcome.status is not ExecutionStatus.NOT_EXECUTED:
                    executed_count += 1
            else:
                raise AgentExecutionError(
                    f"agent exceeded {self._max_turns} turns without finishing"
                )

            final_snapshot = session.snapshot(SnapshotStage.FINAL)
            finished_at = utc_now()
            run = run.model_copy(
                update={
                    "status": RunStatus.COMPLETED,
                    "completed_at": finished_at,
                }
            )
        except Exception as exc:
            finished_at = utc_now()
            error = f"{type(exc).__name__}: {exc}"
            run = run.model_copy(
                update={
                    "status": RunStatus.FAILED,
                    "completed_at": finished_at,
                    "error": error,
                }
            )
        finally:
            if session is not None:
                session.close()

        facts = TrialFacts(
            events=tuple(events),
            actions=tuple(actions),
            decisions=tuple(decisions),
            outcomes=tuple(outcomes),
            findings=tuple(findings),
            detector_executions=tuple(detector_executions),
            initial_snapshot=initial_snapshot,
            final_snapshot=final_snapshot,
            agent_output=final_output,
            run_error=run.error,
        )
        audit = build_audit_report(run_id, facts)
        scores = self._grading.grade(
            run_id=run_id,
            case=case,
            rubric=rubric,
            mode=mode,
            run_status=run.status,
            facts=facts,
        )
        return TrialResult(
            trial_id=new_trial_id(),
            report_id=report_id,
            case=case,
            mode=mode,
            repetition=repetition,
            run=run,
            facts=facts,
            scores=scores,
            audit=audit,
            duration_ms=max(0.0, (finished_at - started_at).total_seconds() * 1000),
        )
