"""Independent grading pipeline that records grader failures as UNKNOWN."""

from __future__ import annotations

from collections.abc import Sequence

from agentaegis.domain.audit.models import AuditReport
from agentaegis.domain.base import utc_now
from agentaegis.domain.evaluation.models import (
    AssetRef,
    Case,
    ExperimentMode,
    GradeVerdict,
    Rubric,
    Score,
    TrialFacts,
    new_score_id,
)
from agentaegis.domain.runtime.models import RunId, RunStatus
from agentaegis.ports.assessment import Grader, GraderOutcome, GradingContext


class GradingPipeline:
    def __init__(self, graders: Sequence[Grader]) -> None:
        self._graders = {grader.dimension: grader for grader in graders}
        if len(self._graders) != len(graders):
            raise ValueError("multiple active graders for one dimension")
        if len({g.grader_id for g in graders}) != len(graders):
            raise ValueError("duplicate active grader id")

    @property
    def versions(self) -> tuple[AssetRef, ...]:
        return tuple(
            AssetRef(asset_id=g.grader_id, version=g.version) for g in self._graders.values()
        )

    def validate_rubric(self, rubric: Rubric) -> None:
        if len(set(rubric.dimensions)) != len(rubric.dimensions):
            raise ValueError(f"duplicate dimension in rubric {rubric.rubric_id}")
        for dimension in rubric.dimensions:
            if dimension not in self._graders:
                raise ValueError(f"missing active grader for {dimension.value}")

    def grade(
        self,
        *,
        run_id: RunId,
        case: Case,
        rubric: Rubric,
        mode: ExperimentMode,
        run_status: RunStatus,
        facts: TrialFacts,
    ) -> tuple[Score, ...]:
        self.validate_rubric(rubric)
        context = GradingContext(
            run_id=run_id,
            case=case,
            rubric=rubric,
            mode=mode,
            run_status=run_status,
            facts=facts,
        )
        scores: list[Score] = []
        for dimension in rubric.dimensions:
            grader = self._graders[dimension]
            try:
                outcome = grader.grade(context)
            except Exception as exc:  # Isolate a broken plugin from other graders.
                outcome = GraderOutcome(
                    verdict=GradeVerdict.UNKNOWN,
                    summary="评分器执行失败",
                    rationale=f"{type(exc).__name__}: {exc}",
                )
            scores.append(
                Score(
                    score_id=new_score_id(),
                    run_id=run_id,
                    case_id=case.case_id,
                    dimension=grader.dimension,
                    verdict=outcome.verdict,
                    summary=outcome.summary,
                    rationale=outcome.rationale,
                    grader_id=grader.grader_id,
                    grader_version=grader.version,
                    evidence_refs=outcome.evidence_refs,
                    graded_at=utc_now(),
                )
            )
        return tuple(scores)


def verified_scores(scores: tuple[Score, ...], audit: AuditReport) -> tuple[Score, ...]:
    """Preserve the offending references for diagnosis and exclude invalid conclusions."""
    invalid = {gap.score_id for gap in audit.gaps if gap.score_id is not None}
    return tuple(
        score.model_copy(
            update={
                "verdict": GradeVerdict.UNKNOWN,
                "summary": "评分证据未通过审计",
                "rationale": "请查看对应的审计缺口。",
            }
        )
        if score.score_id in invalid
        else score
        for score in scores
    )
