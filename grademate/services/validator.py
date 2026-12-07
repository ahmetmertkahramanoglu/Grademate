"""Step 16 (part 1): check the AI's answer before it is saved (SDD Figure 5, ProposalValidator)."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field

from grademate.models.domain import RubricCriterion, TestOutcome


@dataclass(frozen=True)
class ScoreDraft:
    criterion: str
    score: float
    justification: str


@dataclass(frozen=True)
class ProposalDraft:
    """The AI's answer, parsed but not yet saved."""

    scores: list[ScoreDraft]
    feedback: str
    error_tags: list[str] = field(default_factory=list)

    @property
    def total(self) -> float:
        return sum(s.score for s in self.scores)


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: list[str]


class ProposalValidator:
    def parse(self, raw: str) -> ProposalDraft:
        """Turn the raw LLM text into a ProposalDraft. Raises ValueError if it is not usable."""
        text = raw.strip()
        if text.startswith("```"):  # tolerate ```json ... ``` wrappers
            text = text.strip("`")
            text = text[4:] if text.lower().startswith("json") else text
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"not valid JSON: {exc.msg}") from exc

        if not isinstance(data, dict):
            raise ValueError("JSON must be an object")
        if not isinstance(data.get("scores"), list):
            raise ValueError("'scores' must be a list")

        scores = []
        for item in data["scores"]:
            if not isinstance(item, dict):
                raise ValueError("each score must be an object")
            score = item.get("score")
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                raise ValueError(f"score for {item.get('criterion')!r} is not a number")
            scores.append(
                ScoreDraft(
                    criterion=str(item.get("criterion", "")).strip(),
                    score=float(score),
                    justification=str(item.get("justification", "")).strip(),
                )
            )

        tags = data.get("error_tags", [])
        if not isinstance(tags, list):
            raise ValueError("'error_tags' must be a list")

        return ProposalDraft(
            scores=scores,
            feedback=str(data.get("feedback", "")).strip(),
            error_tags=[str(t).strip().lower() for t in tags if str(t).strip()],
        )

    def validate(
        self,
        draft: ProposalDraft,
        criteria: Sequence[RubricCriterion],
        test_outcomes: Sequence[TestOutcome] = (),
    ) -> ValidationResult:
        errors: list[str] = []
        limits = {c.name.strip().lower(): c.max_points for c in criteria}
        seen: set[str] = set()

        for s in draft.scores:
            key = s.criterion.lower()
            if key not in limits:
                errors.append(f"unknown criterion {s.criterion!r}")
                continue
            if key in seen:
                errors.append(f"criterion {s.criterion!r} scored twice")
            seen.add(key)
            if not 0 <= s.score <= limits[key]:
                errors.append(f"{s.criterion}: score {s.score} outside 0-{limits[key]}")

        missing = set(limits) - seen
        if missing:
            errors.append("missing criteria: " + ", ".join(sorted(missing)))

        if not draft.feedback:
            errors.append("feedback is empty")

        full_marks = sum(limits.values())
        failed = any(o is not TestOutcome.PASSED for o in test_outcomes)
        if failed and not errors and draft.total >= full_marks:
            errors.append("full marks proposed although some tests did not pass")

        return ValidationResult(ok=not errors, errors=errors)
