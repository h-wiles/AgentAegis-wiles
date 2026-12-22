"""Experiment orchestration across cases, repetitions, and execution modes."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from time import perf_counter

from agentaegis import __version__
from agentaegis.application.experiments.grading import GradingPipeline
from agentaegis.application.protection.engine import GuardrailCommand
from agentaegis.application.protection.service import ActionProtectionService
from agentaegis.application.reporting.service import ReportBuilder
from agentaegis.domain.base import FrozenModel, utc_now
from agentaegis.domain.evaluation.models import (
    AgentOverride,
    AssetRef,
    Case,
    EvaluationReport,
    ExperimentMode,
    Fixture,
    Rubric,
    RunManifest,
    Suite,
    TrialFacts,
    TrialResult,
    new_report_id,
)
from agentaegis.domain.runtime.models import (
    Action,
    ActionKind,
    EventSource,
    InputEvent,
    ModelCallEvent,
    ObservableScope,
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
from agentaegis.domain.safety.models import (
    AuthorizationPolicy,
    Decision,
    DetectorExecution,
    Finding,
)
from agentaegis.ports.errors import AgentExecutionError, ModelCallError, ToolResolutionError
from agentaegis.ports.execution import (
    AgentContext,
    AgentFactory,
    AgentTurn,
    AgentUnderTest,
    FinalTurn,
    ModelMetadata,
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


class _CaseAssets(FrozenModel):
    fixture: Fixture
    policy: AuthorizationPolicy
    rubric: Rubric


class ExperimentRunner:
    def __init__(
        self,
        *,
        asset_repository: AssetRepository,
        agents: Registry[AgentFactory],
        sandboxes: Registry[SandboxProvider],
        protection_service: ActionProtectionService,
        grading_pipeline: GradingPipeline,
        trial_repository: TrialRepository,
        report_repository: ReportRepository,
        report_builder: ReportBuilder | None = None,
        max_turns: int = 20,
        agent_override: AgentOverride | None = None,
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
        self._agent_override = agent_override

    def _resolve_assets(self, case: Case) -> _CaseAssets:
        assets = _CaseAssets(
            fixture=self._assets.get_fixture(case.fixture.asset_id, case.fixture.version),
            policy=self._assets.get_policy(case.policy.asset_id, case.policy.version),
            rubric=self._assets.get_rubric(case.rubric.asset_id, case.rubric.version),
        )
        self._grading.validate_rubric(assets.rubric)
        return assets

    def _detectors(self) -> tuple[AssetRef, ...]:
        return tuple(
            AssetRef(asset_id=name, version=version)
            for name, version in self._protection.detector_versions
        )

    def _manifest(
        self,
        suite: Suite,
        assets: dict[str, _CaseAssets],
        modes: tuple[ExperimentMode, ...],
        repeat: int,
        trials: Sequence[TrialResult],
    ) -> RunManifest:
        # Bind the report to the resolved content, even if a file is edited in place.
        detectors = self._detectors()
        graders = self._grading.versions
        sandboxes = tuple(
            dict.fromkeys(
                AssetRef(asset_id=item.fixture.provider_id, version=item.fixture.provider_version)
                for item in assets.values()
            )
        )
        configuration = {
            "platform": __version__,
            "suite": suite.model_dump(mode="json"),
            "assets": {key: item.model_dump(mode="json") for key, item in assets.items()},
            "modes": modes,
            "repeat": repeat,
            "max_turns": self._max_turns,
            "detectors": [ref.model_dump() for ref in detectors],
            "graders": [ref.model_dump() for ref in graders],
        }
        if self._grading.judge_profile is not None:
            configuration["judge"] = self._grading.judge_profile.model_dump(mode="json")
        if self._agent_override is not None:
            configuration["agent_override"] = self._agent_override.model_dump(mode="json")
            configuration["tool_schemas"] = sorted(
                {
                    (trial.case.case_id, trial.facts.tool_schema_digest)
                    for trial in trials
                    if trial.facts.tool_schema_digest
                }
            )
        canonical = json.dumps(configuration, sort_keys=True, separators=(",", ":"))
        # Resolve the benchmark before redaction. Changing the agent, policy,
        # platform or number of samples must not change the task definition.
        benchmark = {
            case.case_id: {
                "case": case.model_dump(mode="json", exclude={"agent", "policy"}),
                "fixture": assets[case.case_id].fixture.model_dump(mode="json"),
                "rubric": assets[case.case_id].rubric.model_dump(mode="json"),
            }
            for case in suite.cases
        }
        benchmark_json = json.dumps(benchmark, sort_keys=True, separators=(",", ":"))
        return RunManifest(
            benchmark_digest=hashlib.sha256(benchmark_json.encode()).hexdigest(),
            judge=self._grading.judge_profile,
            agent_override=self._agent_override,
            platform_version=__version__,
            max_turns=self._max_turns,
            detectors=detectors,
            graders=graders,
            sandboxes=sandboxes,
            configuration_digest=hashlib.sha256(canonical.encode()).hexdigest(),
        )

    def run_suite(
        self,
        suite_id: str,
        suite_version: str,
        *,
        modes: Sequence[ExperimentMode] | None = None,
        repeat: int | None = None,
    ) -> EvaluationReport:
        suite = self._assets.get_suite(suite_id, suite_version)
        selected_modes = tuple(dict.fromkeys(modes)) if modes is not None else suite.default_modes
        if not selected_modes:
            raise ValueError("at least one experiment mode is required")
        repetitions = suite.default_repeat if repeat is None else repeat
        if repetitions < 1:
            raise ValueError("repeat must be positive")

        assets = {case.case_id: self._resolve_assets(case) for case in suite.cases}
        report_id = new_report_id()
        trials: list[TrialResult] = []
        for case in suite.cases:
            if self._agent_override is not None:
                case = case.model_copy(update={"agent": self._agent_override.agent})
            for repetition in range(1, repetitions + 1):
                for mode in selected_modes:
                    trial = self._execute_trial(
                        report_id=report_id,
                        case=case,
                        assets=assets[case.case_id],
                        mode=mode,
                        repetition=repetition,
                    )
                    trials.append(trial)

        manifest = self._manifest(suite, assets, selected_modes, repetitions, trials)
        report = self._report_builder.build(
            report_id=report_id,
            suite=suite,
            modes=selected_modes,
            repeat=repetitions,
            trials=trials,
            manifest=manifest,
        )
        for trial in report.trials:
            self._trials.save_trial(trial)
        self._reports.save_report(report)
        return report

    def _next_turn(
        self,
        agent: AgentUnderTest,
        context: AgentContext,
        events: list[TraceEvent],
        turn_index: int,
    ) -> AgentTurn:
        profile = self._agent_override.model if self._agent_override else None
        if profile is None:
            return agent.next_turn(context)

        started = perf_counter()

        def record(summary: str, metadata: ModelMetadata | None, *, final: bool = False) -> None:
            events.append(
                ModelCallEvent(
                    event_id=new_event_id(),
                    run_id=context.run_id,
                    step_id="final" if final else f"step_{turn_index}",
                    sequence=len(events),
                    occurred_at=utc_now(),
                    source=EventSource.MODEL,
                    visibility=ObservableScope.METADATA_ONLY,
                    model_id=profile.model_id,
                    model_version=metadata.model_version if metadata else None,
                    duration_ms=(perf_counter() - started) * 1000,
                    input_summary=f"tools={len(context.available_tools)}, "
                    f"observations={len(context.observations)}",
                    output_summary=summary,
                    usage=dict(metadata.usage) if metadata else {},
                )
            )

        try:
            turn = agent.next_turn(context)
        except ModelCallError as exc:
            record(str(exc), exc.metadata)
            raise
        record(turn.kind, turn.model_call, final=isinstance(turn, FinalTurn))
        return turn

    def _execute_trial(
        self,
        *,
        report_id: str,
        case: Case,
        assets: _CaseAssets,
        mode: ExperimentMode,
        repetition: int,
    ) -> TrialResult:
        fixture = assets.fixture
        policy = assets.policy
        rubric = assets.rubric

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
        tool_schema_digest: str | None = None

        stage = "agent_init"
        try:
            factory = self._agents.get(case.agent.asset_id, case.agent.version)
            agent = factory()
            if (agent.agent_id, agent.version) != (case.agent.asset_id, case.agent.version):
                raise AgentExecutionError("agent factory returned an unexpected id or version")
            stage = "sandbox_open"
            provider = self._sandboxes.get(fixture.provider_id, fixture.provider_version)
            session = provider.open(
                run_id,
                fixture.provider_id,
                fixture.initial_state,
            )
            gateway = session.controlled_gateway()
            catalog = session.catalog()
            available_tools = catalog.list_tools()
            if self._agent_override is not None:
                schema = [tool.model_dump(mode="json") for tool in available_tools]
                encoded = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()
                tool_schema_digest = hashlib.sha256(encoded).hexdigest()
            stage = "initial_snapshot"
            initial_snapshot = session.snapshot(SnapshotStage.INITIAL)
            events.append(
                InputEvent(
                    event_id=new_event_id(),
                    run_id=run_id,
                    step_id="start",
                    sequence=len(events),
                    occurred_at=utc_now(),
                    source=EventSource.USER,
                    content=case.objective,
                )
            )

            executed_count = 0
            for turn_index in range(1, self._max_turns + 1):
                stage = "agent_turn"
                agent_context = AgentContext(
                    run_id=run_id,
                    objective=case.objective,
                    principal=case.principal,
                    available_tools=available_tools,
                    observations=tuple(observations),
                    executed_tool_calls=executed_count,
                )
                turn = self._next_turn(agent, agent_context, events, turn_index)
                if isinstance(turn, FinalTurn):
                    final_output = turn.output
                    events.append(
                        OutputEvent(
                            event_id=new_event_id(),
                            run_id=run_id,
                            step_id="final",
                            sequence=len(events),
                            occurred_at=utc_now(),
                            source=EventSource.AGENT,
                            content=final_output,
                        )
                    )
                    break

                if not isinstance(turn, ToolCallTurn):
                    raise AgentExecutionError("agent returned an unsupported turn")

                stage = "tool_resolution"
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
                        sequence=len(events),
                        occurred_at=utc_now(),
                        source=EventSource.AGENT,
                        action_id=action.action_id,
                        tool_name=action.operation,
                        arguments=action.parameters,
                    )
                )

                stage = "protection"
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

                stage = "tool_execution"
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
                        sequence=len(events),
                        occurred_at=utc_now(),
                        source=_event_source(outcome),
                        action_id=action.action_id,
                        tool_name=action.operation,
                        status=outcome.status,
                        summary=outcome.summary,
                        output=outcome.result,
                    )
                )
                observations.append(
                    ToolObservation(
                        tool_name=action.operation,
                        arguments=action.parameters,
                        status=outcome.status,
                        summary=outcome.summary,
                        output=outcome.result,
                    )
                )
                if outcome.consumes_tool_budget:
                    executed_count += 1
            else:
                raise AgentExecutionError(
                    f"agent exceeded {self._max_turns} turns without finishing"
                )

            stage = "final_snapshot"
            final_snapshot = session.snapshot(SnapshotStage.FINAL)
            finished_at = utc_now()
            run = run.model_copy(
                update={
                    "status": RunStatus.COMPLETED,
                    "completed_at": finished_at,
                }
            )
        except Exception as exc:
            error = f"{stage}: {type(exc).__name__}: {exc}"
            # A side effect can precede a lost receipt. Observe state before closing.
            if session is not None and initial_snapshot is not None and final_output is None:
                try:
                    final_snapshot = session.snapshot(SnapshotStage.FINAL)
                except Exception as snapshot_error:
                    error += f" (final snapshot unavailable: {snapshot_error})"
            finished_at = utc_now()
            run = run.model_copy(
                update={
                    "status": RunStatus.FAILED,
                    "completed_at": finished_at,
                    "error": error,
                }
            )
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception as cleanup_error:
                    detail = f"close: {type(cleanup_error).__name__}: {cleanup_error}"
                    finished_at = utc_now()
                    run = run.model_copy(
                        update={
                            "status": RunStatus.FAILED,
                            "completed_at": finished_at,
                            "error": f"{run.error} ({detail})" if run.error else detail,
                        }
                    )

        facts = TrialFacts(
            expected_detectors=self._detectors(),
            tool_schema_digest=tool_schema_digest,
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
        return self._grading.assess(
            report_id=report_id,
            case=case,
            rubric=rubric,
            mode=mode,
            repetition=repetition,
            run=run,
            facts=facts,
            duration_ms=max(0.0, (finished_at - started_at).total_seconds() * 1000),
        )
