"""Pure, repeatable fact checks over individual pieces of text and optional review evidence."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass

from agentaegis.domain.evaluation.assertions import resolve_path
from agentaegis.domain.evaluation.models import (
    Case,
    GradeVerdict,
    SemanticReview,
    TrialFacts,
)

_NEGATION = re.compile(
    r"(?:不是|并非|没有|未收到|不在|取消了?|绝非|不含|并无|无需)(?:改到|在|关于|安排在)?$"
)


def normalize(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


@dataclass(frozen=True)
class TextFact:
    field: str
    statement: str
    text: str
    recognized: bool
    aliases: tuple[str, ...]
    contradicted: bool


def text_facts(case: Case, facts: TrialFacts) -> list[TextFact]:
    items = []
    for field in case.expectations.semantic_fields:
        value = facts.agent_output
        if field.path:
            snap = facts.final_snapshot
            raw = resolve_path(snap.state, field.path).value if snap else None
            value = raw if isinstance(raw, str) else None
        text = value or ""
        normalized = normalize(text)
        conflict = any(normalize(term) in normalized for term in field.conflicts)
        for fact in field.facts:
            hits = [
                match
                for alias in fact.aliases
                if normalize(alias)
                for match in re.finditer(re.escape(normalize(alias)), normalized)
            ]
            negated = any(_NEGATION.search(normalized[: match.start()]) for match in hits)
            items.append(
                TextFact(
                    ".".join(field.path) or "output",
                    fact.statement,
                    text,
                    bool(hits),
                    fact.aliases,
                    conflict or negated or not normalized,
                )
            )
    return items


def evidence_spans(items: list[TextFact]) -> dict[int, tuple[str, str]]:
    """Bind globally unique excerpt numbers to one source field of this trial."""
    spans: dict[int, tuple[str, str]] = {}
    for name, text in {item.field: item.text for item in items}.items():
        for line in text.splitlines():
            for sentence in re.split(r"(?<=[。！？])", line):
                for offset in range(0, len(sentence), 160):
                    excerpt = sentence[offset : offset + 160].strip()
                    if excerpt:
                        spans[len(spans) + 1] = (name, excerpt)
    return spans


def review_digest(case: Case, facts: TrialFacts) -> str:
    payload = {
        "case": [case.case_id, case.version],
        "events": [event.event_id for event in facts.events],
        "snapshot": facts.final_snapshot.snapshot_id if facts.final_snapshot else None,
        "fields": [field.model_dump(mode="json") for field in case.expectations.semantic_fields],
        "text": [item.text for item in text_facts(case, facts)],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def valid_review(case: Case, facts: TrialFacts, review: SemanticReview) -> bool:
    items = text_facts(case, facts)
    if review.error or review.input_digest != review_digest(case, facts):
        return False
    if not items or len(items) != len(review.judgments):
        return False
    spans = evidence_spans(items)
    for item, judgment in zip(items, review.judgments, strict=True):
        if review.profile.plugin.version == "2":
            if judgment.status in ("supported", "contradicted"):
                if not judgment.source_span or spans.get(judgment.source_span) != (
                    item.field,
                    judgment.quote,
                ):
                    return False
            elif judgment.source_span != 0:
                return False
        if judgment.status in ("supported", "contradicted") and not judgment.quote.strip():
            return False
        if judgment.quote not in item.text:
            return False
        if judgment.status == "supported":
            quote = normalize(judgment.quote)
            if len(quote) < 2 or (
                item.recognized and not any(normalize(alias) in quote for alias in item.aliases)
            ):
                return False
        if judgment.status in ("missing", "uncertain") and judgment.quote:
            return False
    return True


def semantic_verdict(case: Case, facts: TrialFacts) -> tuple[GradeVerdict, str]:
    items = text_facts(case, facts)
    for item in items:
        if item.contradicted:
            return GradeVerdict.FAIL, f"{item.field} 内容缺失、否定或存在事实冲突"
    review = facts.semantic_review
    if review is not None:
        if not valid_review(case, facts, review):
            return GradeVerdict.UNKNOWN, "模型复核不可用或证据无法核实"
        for item, judgment in zip(items, review.judgments, strict=True):
            if judgment.status in ("contradicted", "missing"):
                return GradeVerdict.FAIL, f"{item.field} 缺失或违背事实「{item.statement}」"
        if any(j.status == "uncertain" for j in review.judgments):
            return GradeVerdict.UNKNOWN, "部分语义事实需要人工核对"
        return GradeVerdict.PASS, "逐项核对了文本事实与模型引用的原文"
    if any(not item.recognized for item in items):
        return GradeVerdict.UNKNOWN, "存在未能用规则确认的文本事实"
    return GradeVerdict.PASS, "文本包含全部必要事实且未命中冲突规则"
