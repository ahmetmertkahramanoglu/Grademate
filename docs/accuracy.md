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
