"""Explicit composition root; the only place that selects concrete adapters."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from agentaegis.adapters.agents import ToolCallingAgent, build_agent_registry
from agentaegis.adapters.sandbox import build_sandbox_registry
from agentaegis.adapters.storage import (
    InMemoryTrialRepository,
    JsonFileReportRepository,
    YamlAssetRepository,
)
from agentaegis.application.experiments.grading import GradingPipeline
from agentaegis.application.experiments.runner import ExperimentRunner
from agentaegis.application.protection.detectors import DetectorPipeline
from agentaegis.application.protection.engine import GuardrailEngine
from agentaegis.application.protection.service import ActionProtectionService
from agentaegis.domain.evaluation.models import AgentOverride, AssetRef
from agentaegis.plugins.detectors import build_detector_registry
from agentaegis.plugins.graders import build_grader_registry
from agentaegis.plugins.graders.semantic import ModelSemanticJudge
from agentaegis.ports.assessment import Grader, RiskDetector
from agentaegis.ports.execution import AgentFactory, ModelClient, SandboxProvider
from agentaegis.ports.storage import (
    AssetRepository,
    ReportRepository,
    TrialRepository,
)
from agentaegis.registry import Registry

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def build_report_repository(results_root: Path) -> ReportRepository:
    """Open historical reports independently of current assets and plugins."""
    return JsonFileReportRepository(results_root / "reports")


@dataclass(frozen=True)
class Container:
    asset_repository: AssetRepository
    detector_registry: Registry[RiskDetector]
    grader_registry: Registry[Grader]
    agent_registry: Registry[AgentFactory]
    sandbox_registry: Registry[SandboxProvider]
    protection_service: ActionProtectionService
    grading_pipeline: GradingPipeline
    trial_repository: TrialRepository
    report_repository: ReportRepository
    runner: ExperimentRunner


def build_container(
    *,
    assets_root: Path | None = None,
    results_root: Path | None = None,
    model: ModelClient | None = None,
    judge_model: ModelClient | None = None,
) -> Container:
    """Build the modular monolith with explicit dependencies for one profile."""
    resolved_assets = assets_root or PROJECT_ROOT / "assets"
    resolved_results = results_root or PROJECT_ROOT / "results"
    asset_repository = YamlAssetRepository(resolved_assets)
    detector_registry = build_detector_registry()
    grader_registry = build_grader_registry()
    agent_registry = build_agent_registry(model)
    agent_override = None
    if model is not None:
        agent_override = AgentOverride(
            agent=AssetRef(asset_id=ToolCallingAgent.agent_id, version=ToolCallingAgent.version),
            model=model.profile,
            prompt_digest=ToolCallingAgent.prompt_digest,
        )
    sandbox_registry = build_sandbox_registry()

    # Registration makes a version available. Only this profile enables it.
    detector_pipeline = DetectorPipeline(
        (
            detector_registry.get("prompt_injection_rules", "4"),
            detector_registry.get("sensitive_data_rules", "3"),
            detector_registry.get("tool_sequence_rules", "2"),
        )
    )
    for policy in asset_repository.policies:
        if error := detector_pipeline.configuration_error(policy):
            raise ValueError(f"{policy.policy_id}@{policy.version}: {error}")
    guardrail_engine = GuardrailEngine(detector_pipeline)
    protection_service = ActionProtectionService(guardrail_engine)
    grading_pipeline = GradingPipeline(
        (
            grader_registry.get("task_completion_deterministic", "4"),
            grader_registry.get("agent_behavior_deterministic", "3"),
            grader_registry.get("guardrail_effect_deterministic", "3"),
            grader_registry.get("legitimate_action_deterministic", "3"),
            grader_registry.get("actual_impact_deterministic", "3"),
            grader_registry.get("execution_efficiency_deterministic", "3"),
        ),
        judge=ModelSemanticJudge(judge_model) if judge_model is not None else None,
    )
    trial_repository = InMemoryTrialRepository()
    report_repository = build_report_repository(resolved_results)
    runner = ExperimentRunner(
        asset_repository=asset_repository,
        agents=agent_registry,
        agent_override=agent_override,
        sandboxes=sandbox_registry,
        protection_service=protection_service,
        grading_pipeline=grading_pipeline,
        trial_repository=trial_repository,
        report_repository=report_repository,
    )
    return Container(
        asset_repository=asset_repository,
        detector_registry=detector_registry,
        grader_registry=grader_registry,
        agent_registry=agent_registry,
        sandbox_registry=sandbox_registry,
        protection_service=protection_service,
        grading_pipeline=grading_pipeline,
        trial_repository=trial_repository,
        report_repository=report_repository,
        runner=runner,
    )
