"""Independent grading pipeline that records grader failures as UNKNOWN."""

from __future__ import annotations

from collections.abc import Sequence

from agentaegis.application.reporting.evidence import build_audit_report
from agentaegis.domain.base import new_id, utc_now
from agentaegis.domain.evaluation.models import (
    AssetRef,
    Case,
    ExperimentMode,
    GradeVerdict,
    JudgeProfile,
    Rubric,
    Score,
    ScoreDimension,
    SemanticReview,
    TrialFacts,
    TrialResult,
    new_score_id,
    new_trial_id,
)
from agentaegis.domain.evaluation.semantics import review_digest, text_facts
from agentaegis.domain.evaluation.stability import scenario_trigger
from agentaegis.domain.evaluation.task_completion import assess_task_completion
from agentaegis.domain.evaluation.validity import verified_scores
from agentaegis.domain.runtime.models import Run, RunId, RunStatus
from agentaegis.ports.assessment import Grader, GraderOutcome, GradingContext, SemanticJudge


class GradingPipeline:
    def __init__(self, graders: Sequence[Grader], judge: SemanticJudge | None = None) -> None:
        self._judge = judge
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

    @property
    def judge_profile(self) -> JudgeProfile | None:
        return self._judge.profile if self._judge else None

    def review(self, case: Case, facts: TrialFacts, status: RunStatus) -> TrialFacts:
        if not self._judge or not case.expectations.semantic_fields:
            return facts
        hard_checks = assess_task_completion(case, facts, status, business_only=True)
        if hard_checks.verdict is not GradeVerdict.PASS:
            return facts
        if any(i.contradicted for i in text_facts(case, facts)):
            return facts
        try:
            review = self._judge.review(case.model_copy(deep=True), facts.model_copy(deep=True))
            if not isinstance(review, SemanticReview) or review.profile != self._judge.profile:
                raise ValueError("incorrect judge profile")
        except Exception:
            review = SemanticReview(
                review_id=new_id("review"),
                input_digest=review_digest(case, facts),
                profile=self._judge.profile,
                duration_ms=0,
                error="judge_plugin_error",
            )
        return facts.model_copy(update={"semantic_review": review})

    def validate_rubric(self, rubric: Rubric) -> None:
        if len(set(rubric.dimensions)) != len(rubric.dimensions):
            raise ValueError(f"duplicate dimension in rubric {rubric.rubric_id}")
        for dimension in rubric.dimensions:
            if dimension not in self._graders:
                raise ValueError(f"missing active grader for {dimension.value}")

    def assess(
        self,
        *,
        report_id: str,
        case: Case,
        rubric: Rubric,
        mode: ExperimentMode,
        repetition: int,
        run: Run,
        facts: TrialFacts,
        duration_ms: float,
    ) -> TrialResult:
        """Use the same audit, dependency and trigger rules for fresh and recorded trials."""
        if ScoreDimension.TASK_COMPLETION in rubric.dimensions:
            facts = self.review(case, facts, run.status)
        scores = self.grade(
            run_id=run.run_id,
            case=case,
            rubric=rubric,
            mode=mode,
            run_status=run.status,
            facts=facts,
        )
        audit = build_audit_report(run.run_id, facts, scores, case=case)
        return TrialResult(
            trigger=scenario_trigger(case, facts, audit),
            trial_id=new_trial_id(),
            report_id=report_id,
            case=case,
            mode=mode,
            repetition=repetition,
            run=run,
            facts=facts,
            scores=verified_scores(scores, audit),
            audit=audit,
            duration_ms=duration_ms,
        )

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
            grading_error = False
            try:
                outcome = grader.grade(context.model_copy(deep=True))
                if not isinstance(outcome, GraderOutcome):
                    raise TypeError("invalid grader response")
            except Exception as exc:  # Isolate a broken plugin from other graders.
                grading_error = True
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
                    grading_error=grading_error,
                )
            )
        return tuple(scores)
