"""Independent grading pipeline that records grader failures as UNKNOWN."""

from __future__ import annotations

from collections.abc import Sequence

from agentaegis.domain.base import utc_now
from agentaegis.domain.evaluation.models import (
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
        self._graders = tuple(graders)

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
        context = GradingContext(
            run_id=run_id,
            case=case,
            rubric=rubric,
            mode=mode,
            run_status=run_status,
            facts=facts,
        )
        scores: list[Score] = []
        for grader in self._graders:
            if grader.dimension not in rubric.dimensions:
                continue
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
