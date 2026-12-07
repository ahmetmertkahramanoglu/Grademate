"""Run the whole evaluation pipeline on the 30-file test set (step 16 check, step 23 input).

Needs Docker Desktop running and LLM_API_KEY in .env.

    python -m grademate.tools.run_test_set
    python -m grademate.tools.run_test_set --only factorial

Prints one line per file and a summary comparing the AI total with the hand-given total
in tests/data/scores.csv.
"""

import argparse
import csv
from pathlib import Path

from grademate.config import load_settings
from grademate.models.domain import Assignment, RubricCriterion, TestCase
from grademate.services.evaluation import EvaluationService
from grademate.services.llm import GeminiClient

DATA_DIR = Path(__file__).resolve().parents[2] / "tests" / "data"

ASSIGNMENTS = {
    "factorial": ("Factorial", "Write factorial(n) and print factorial(5).", "120"),
    "average": ("Average", "Write average(numbers) and print average([1, 2, 3]).", "2.0"),
    "wordcount": (
        "Word count",
        'Write word_count(text) and print word_count("hello world").',
        "2",
    ),
}


def build_assignment(key: str) -> Assignment:
    title, description, expected = ASSIGNMENTS[key]
    return Assignment(
        title=title,
        description=description,
        max_points=10,
        criteria=[
            RubricCriterion(name="Correctness", max_points=7, position=0,
                            description="Gives the right output, including edge cases."),
            RubricCriterion(name="Readability", max_points=3, position=1,
                            description="Clear names and simple structure."),
        ],
        test_cases=[TestCase(input="", expected_output=expected)],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=sorted(ASSIGNMENTS), help="run one assignment only")
    args = parser.parse_args()

    settings = load_settings()
    service = EvaluationService(llm=GeminiClient(settings.llm_api_key, settings.llm_model))
    assignments = {key: build_assignment(key) for key in ASSIGNMENTS}

    with open(DATA_DIR / "scores.csv", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r.get("file")]
    if args.only:
        rows = [r for r in rows if r["assignment"] == args.only]

    within, compared = 0, 0
    print(f"{'file':40} {'status':22} {'AI':>5} {'hand':>5}")
    for row in rows:
        code = (DATA_DIR / row["file"]).read_text(encoding="utf-8")
        outcome = service.evaluate_code(code, assignments[row["assignment"]])
        hand = float(row["total"])
        ai = outcome.draft.total if outcome.draft else None
        if ai is not None:
            compared += 1
            within += abs(ai - hand) <= 1.0  # 10% of 10 points
        ai_text = f"{ai:5.1f}" if ai is not None else "    -"
        print(f"{row['file']:40} {outcome.status.value:22} {ai_text} {hand:5.1f}")
        if outcome.manual_reason:
            print(f"    -> {outcome.manual_reason}")

    print(f"\n{len(rows)} files evaluated, none crashed.")
    if compared:
        print(f"AI within 10% of hand score: {within}/{compared} ({100 * within / compared:.0f}%)")


if __name__ == "__main__":
    main()
