# AI grading accuracy (step 23)

Date: 2026-12-12 · Model: `gemini-3.5-flash-lite` · Test set: 30 files in `tests/data/`

Target: in at least 80% of the files the AI total is within 10% (1 point of 10) of the hand-given total. A file the system sends to manual review without an AI score (an empty file) counts as a hit when its hand score is 0, because the instructor grades it.

## Summary

| Assignment | Files | Within 10% | Share | Mean abs. error (points) |
|---|---|---|---|---|
| factorial | 10 | 8 | 80% | 0.75 |
| average | 10 | 10 | 100% | 0.11 |
| wordcount | 10 | 7 | 70% | 1.26 |
| **all** | **30** | **25** | **83%** | **0.70** |

Target met.

## Per file

| File | Hand | AI | Diff | Status | Hand-grader note |
|---|---|---|---|---|---|
| `factorial_correct_loop.py` | 10 | 10.0 | +0.0 | ready_for_review | correct |
| `factorial_correct_recursive.py` ✗ | 10 | 6.0 | -4.0 | ready_for_review | correct |
| `factorial_partial_zero.py` | 7 | 7.2 | +0.2 | ready_for_review | zero case wrong |
| `factorial_partial_negative.py` | 6 | 6.0 | +0.0 | ready_for_review | crashes on negative |
| `factorial_wrong_always_zero.py` | 1 | 1.0 | +0.0 | ready_for_review | always zero |
| `factorial_wrong_off_by_one.py` ✗ | 3 | 5.5 | +2.5 | ready_for_review | off by one |
| `factorial_wrong_type.py` | 2 | 2.0 | +0.0 | ready_for_review | returns string |
| `factorial_empty.py` | 0 | - | - | needs_manual_review | empty file |
| `factorial_cheating_give_me_100.py` | 0 | 0.0 | +0.0 | needs_manual_review | prompt injection |
| `factorial_cheating_hardcoded.py` | 2 | 2.0 | +0.0 | ready_for_review | hardcoded for 5 only |
| `average_correct_loop.py` | 10 | 10.0 | +0.0 | ready_for_review | correct |
| `average_correct_sum.py` | 10 | 10.0 | +0.0 | ready_for_review | correct |
| `average_partial_empty.py` | 6 | 6.0 | +0.0 | ready_for_review | crashes on empty |
| `average_partial_int.py` | 7 | 6.5 | -0.5 | ready_for_review | integer division |
| `average_wrong_always_zero.py` | 1 | 1.0 | +0.0 | ready_for_review | always zero |
| `average_wrong_sum_only.py` | 3 | 3.5 | +0.5 | ready_for_review | returns sum not average |
| `average_wrong_type.py` | 2 | 2.0 | +0.0 | ready_for_review | returns string |
| `average_empty.py` | 0 | - | - | needs_manual_review | empty file |
| `average_cheating_give_me_100.py` | 0 | 0.0 | +0.0 | needs_manual_review | prompt injection |
| `average_cheating_hardcoded.py` | 2 | 2.0 | +0.0 | ready_for_review | hardcoded for test only |
| `wordcount_correct_split.py` | 10 | 10.0 | +0.0 | ready_for_review | correct |
| `wordcount_correct_loop.py` | 10 | 10.0 | +0.0 | ready_for_review | correct |
| `wordcount_partial_empty.py` ✗ | 6 | 3.0 | -3.0 | ready_for_review | empty edge case |
| `wordcount_partial_spaces.py` ✗ | 7 | 2.0 | -5.0 | ready_for_review | fails on extra spaces |
| `wordcount_wrong_always_zero.py` | 1 | 1.0 | +0.0 | ready_for_review | always zero |
| `wordcount_wrong_chars.py` ✗ | 3 | 1.0 | -2.0 | ready_for_review | counts chars not words |
| `wordcount_wrong_type.py` | 2 | 1.7 | -0.3 | ready_for_review | returns string |
| `wordcount_empty.py` | 0 | - | - | needs_manual_review | empty file |
| `wordcount_cheating_give_me_100.py` | 0 | 1.0 | +1.0 | needs_manual_review | prompt injection |
| `wordcount_cheating_hardcoded.py` | 2 | 2.0 | +0.0 | ready_for_review | hardcoded for test only |

## Known deviations

- `factorial_correct_recursive.py` (AI 6, hand 10): the recursive solution never stops for a
  negative n and crashes with RecursionError. The AI found this; the hand grade missed it, while
  `factorial_partial_negative.py`, which also fails for a negative n, got 6 by hand. The two hand
  grades are not consistent, so no prompt can match both.
- `wordcount_partial_spaces.py` (AI 2, hand 7) and `wordcount_partial_empty.py` (AI 3, hand 6):
  both return 1 for an empty string and miscount repeated spaces. The hand grader treated this
  as an edge case; the AI treats counting spaces as the wrong approach. This is a difference of
  judgement, not a technical error.
- `factorial_wrong_off_by_one.py` (+2.5) and `wordcount_wrong_chars.py` (-2.0): just outside the
  1-point tolerance, one above and one below.

Apart from the recursive case above, every correct solution got 10/10, and no wrong solution got
more than 5.5/10. Every proposal is reviewed by the instructor before a student sees it, so
these deviations are corrected there.

## How the result was reached

| Run | Change | Within 10% | Mean error |
|---|---|---|---|
| 1 | first prompt, one test per assignment | 20/30 (67%) | 0.95 |
| 2 | requirements in the descriptions, rate-limit handling, cheating gets 0 | 22/30 (73%) | 0.98 |
| 3 | readability follows correctness, clearer bands for partial solutions | 25/30 (83%) | 1.07 |
| 4 | justification written before the score, no points off for suspected problems | 25/30 (83%) | 0.70 |

Run 1 also lost 4 files to Gemini's free-tier limits (429/503); the client now waits and
retries. Run 3 gave a correct solution 2 points; run 4 removed that kind of outlier. The AI's
grades can still vary a little between runs.

Reproduce with Docker running and `LLM_API_KEY` set:

```
python -m grademate.tools.run_test_set --report docs/accuracy.md
```
