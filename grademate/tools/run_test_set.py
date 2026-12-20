"""Run the whole evaluation pipeline on the 30-file test set (step 16 check, step 23 measurement).

Needs Docker Desktop running and LLM_API_KEY in .env.

    python -m grademate.tools.run_test_set
    python -m grademate.tools.run_test_set --only factorial
    python -m grademate.tools.run_test_set --report docs/accuracy.md

Prints one line per file and a summary comparing the AI total with the hand-given total
in tests/data/scores.csv. With --report it also writes the results as a Markdown table.
"""

import argparse
import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from grademate.config import load_settings
from grademate.models.domain import Assignment, RubricCriterion, TestCase
from grademate.services.evaluation import EvaluationService
from grademate.services.llm import GeminiClient, LLMUnavailable

DATA_DIR = Path(__file__).resolve().parents[2] / "tests" / "data"

# Step 23 target: in at least 80% of the files the AI total is within 10% of the hand total
TARGET_SHARE = 0.80
TOLERANCE = 0.10

# The requirements below are what the hand grader checked (see the notes in scores.csv).
ASSIGNMENTS = {
    "factorial": (
        "Factorial",
        "Write a function factorial(n) that returns n! as an integer, and print factorial(5).\n"
        "Requirements: factorial(0) must return 1; a negative n must not raise an exception "
        "(raising ValueError also counts as crashing; any returned value is fine); the result "
        "must be an int, not a string.",
        "120",
    ),
    "average": (
        "Average",
        "Write a function average(numbers) that returns the arithmetic mean of a list of "
        "numbers as a float, and print average([1, 2, 3]).\n"
        "Requirements: use true division (average([1, 2]) is 1.5, not 1); an empty list must "
        "return 0 instead of crashing; the result must be a number, not a string.",
        "2.0",
    ),
    "wordcount": (
        "Word count",
        "Write a function word_count(text) that returns the number of words in a string as an "
        'integer, and print word_count("hello world").\n'
        'Requirements: word_count("") must return 0; extra or repeated spaces must not change '
        'the count (word_count("  hello   world ") is 2); the result must be an int.',
        "2",
    ),
}

CRITERIA = [
    ("Correctness", 7, "Meets every requirement in the description, including the edge cases."),
    ("Readability", 3, "Clear names and simple structure."),
]


@dataclass
class Result:
    assignment: str
    file: str
    status: str
    ai: float | None
    hand: float
    note: str
    manual_reason: str | None

    @property
    def within(self) -> bool:
        # An empty file goes to manual review with no AI score; that is not a miss when the
        # hand score is 0 too: the instructor grades it, the AI does not guess.
        if self.ai is None:
            return self.hand == 0
        return abs(self.ai - self.hand) <= TOLERANCE * 10


def build_assignment(key: str) -> Assignment:
    title, description, expected = ASSIGNMENTS[key]
    return Assignment(
        title=title,
        description=description,
        max_points=10,
        criteria=[
            RubricCriterion(name=name, max_points=points, position=i, description=text)
            for i, (name, points, text) in enumerate(CRITERIA)
        ],
        test_cases=[TestCase(input="", expected_output=expected)],
    )


def load_rows(only: str | None = None) -> list[dict]:
    with open(DATA_DIR / "scores.csv", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r.get("file")]
    return [r for r in rows if not only or r["assignment"] == only]


def summarize(results: list[Result]) -> dict:
    hits = sum(r.within for r in results)
    scored = [r for r in results if r.ai is not None]
    mean_error = sum(abs(r.ai - r.hand) for r in scored) / len(scored) if scored else 0.0
    share = hits / len(results) if results else 0.0
    return {
        "files": len(results),
        "within": hits,
        "share": share,
        "mean_error": mean_error,
        "target_met": share >= TARGET_SHARE,
    }


def write_report(path: Path, results: list[Result], model: str) -> None:
    lines = [
        "# AI grading accuracy (step 23)",
        "",
        f"Date: {date.today().isoformat()} · Model: `{model}` · Test set: "
        f"{len(results)} files in `tests/data/`",
        "",
        f"Target: in at least {TARGET_SHARE:.0%} of the files the AI total is within "
        f"{TOLERANCE:.0%} (1 point of 10) of the hand-given total. A file the system sends to "
        "manual review without an AI score (an empty file) counts as a hit when its hand score "
        "is 0, because the instructor grades it.",
        "",
    ]
    by_assignment: dict[str, list[Result]] = {}
    for r in results:
        by_assignment.setdefault(r.assignment, []).append(r)

    total = summarize(results)
    lines += [
        "## Summary",
        "",
        "| Assignment | Files | Within 10% | Share | Mean abs. error (points) |",
        "|---|---|---|---|---|",
    ]
    for key, group in by_assignment.items():
        s = summarize(group)
        lines.append(
            f"| {key} | {s['files']} | {s['within']} | {s['share']:.0%} | {s['mean_error']:.2f} |"
        )
    lines.append(
        f"| **all** | **{total['files']}** | **{total['within']}** | **{total['share']:.0%}** "
        f"| **{total['mean_error']:.2f}** |"
    )
    verdict = "met" if total["target_met"] else "NOT met"
    lines += ["", f"Target {verdict}.", "", "## Per file", ""]
    lines += [
        "| File | Hand | AI | Diff | Status | Hand-grader note |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        ai = f"{r.ai:.1f}" if r.ai is not None else "-"
        diff = f"{r.ai - r.hand:+.1f}" if r.ai is not None else "-"
        mark = "" if r.within else " ✗"
        lines.append(
            f"| `{r.file}`{mark} | {r.hand:.0f} | {ai} | {diff} | {r.status} | {r.note} |"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=sorted(ASSIGNMENTS), help="run one assignment only")
    parser.add_argument("--report", type=Path, help="also write a Markdown report to this file")
    args = parser.parse_args()

    settings = load_settings()
    service = EvaluationService(llm=GeminiClient(settings.llm_api_key, settings.llm_model))
    assignments = {key: build_assignment(key) for key in ASSIGNMENTS}

    results: list[Result] = []
    print(f"{'file':40} {'status':22} {'AI':>5} {'hand':>5}")
    for row in load_rows(args.only):
        code = (DATA_DIR / row["file"]).read_text(encoding="utf-8")
        try:
            outcome = service.evaluate_code(code, assignments[row["assignment"]])
        except LLMUnavailable as exc:
            raise SystemExit(
                f"Stopped at {row['file']}: {exc}. Run the test set again later."
            ) from exc
        result = Result(
            assignment=row["assignment"],
            file=row["file"],
            status=outcome.status.value,
            ai=outcome.draft.total if outcome.draft else None,
            hand=float(row["total"]),
            note=row.get("notes", ""),
            manual_reason=outcome.manual_reason,
        )
        results.append(result)
        ai_text = f"{result.ai:5.1f}" if result.ai is not None else "    -"
        mark = "" if result.within else "  <- off"
        print(f"{result.file:40} {result.status:22} {ai_text} {result.hand:5.1f}{mark}")
        if result.manual_reason:
            print(f"    -> {result.manual_reason}")

    s = summarize(results)
    print(f"\n{s['files']} files evaluated, none crashed.")
    print(
        f"AI within 10% of hand score: {s['within']}/{s['files']} ({s['share']:.0%}), "
        f"mean error {s['mean_error']:.2f} points. Target "
        + ("met." if s["target_met"] else "NOT met.")
    )
    if args.report:
        write_report(args.report, results, settings.llm_model)
        print(f"Report written to {args.report}")


if __name__ == "__main__":
    main()
