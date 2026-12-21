from grademate.services.llm import PromptBuilder
from grademate.tools.run_test_set import (
    ASSIGNMENTS,
    Result,
    build_assignment,
    load_rows,
    summarize,
    write_report,
)


def result(ai, hand, file="f.py"):
    return Result("factorial", file, "ready_for_review", ai, hand, "note", None)


def test_every_test_set_file_has_an_assignment():
    rows = load_rows()
    assert len(rows) == 30
    assert {r["assignment"] for r in rows} == set(ASSIGNMENTS)


def test_within_ten_percent():
    assert result(9.0, 10).within
    assert not result(8.5, 10).within
    # empty file: no AI score, instructor grades it
    assert result(None, 0).within
    assert not result(None, 6).within


def test_summarize():
    s = summarize([result(10, 10), result(7, 7), result(3, 7), result(None, 0)])
    assert s["within"] == 3 and s["files"] == 4
    assert s["share"] == 0.75 and not s["target_met"]
    assert round(s["mean_error"], 2) == 1.33


def test_requirements_reach_the_prompt():
    assignment = build_assignment("factorial")
    prompt = PromptBuilder().build(assignment, "print(120)", [])
    assert "factorial(0) must return 1" in prompt.data_block
    assert "hard-coded answer" in prompt.system


def test_write_report(tmp_path):
    path = tmp_path / "docs" / "accuracy.md"
    write_report(path, [result(10, 10, "a.py"), result(5, 10, "b.py")], "gemini-test")
    text = path.read_text(encoding="utf-8")
    assert "gemini-test" in text
    assert "| **all** | **2** | **1** | **50%**" in text
    assert "`b.py` ✗" in text
    assert "Target NOT met." in text
