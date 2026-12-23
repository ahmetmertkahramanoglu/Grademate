"""The Excel report has real columns, numbers and a class average."""

from io import BytesIO

from openpyxl import load_workbook

from grademate.services.report_export import build_report_xlsx

CRITERIA = [("1", "Correctness", 45), ("2", "Readability", 15)]


def read(rows):
    return load_workbook(BytesIO(build_report_xlsx(CRITERIA, rows))).active


def row(student, scores, total, status="returned"):
    return {"student": student, "scores": scores, "total": total, "status": status}


def test_report_has_one_cell_per_value():
    sheet = read(
        [
            row("Ahmet Kahramanoğlu", {"1": 45.0, "2": 15.0}, 60.0),
            row("Zeynep Şüheda Kaya", {"1": 22.0, "2": 10.0}, 32.0),
        ]
    )

    assert list(sheet.values) == [
        ("Student", "Correctness (max 45)", "Readability (max 15)", "Total", "Status"),
        ("Ahmet Kahramanoğlu", 45, 15, 60, "Returned"),
        ("Zeynep Şüheda Kaya", 22, 10, 32, "Returned"),
        ("Class average", 33.5, 12.5, 46, None),
    ]


def test_missing_scores_stay_empty_and_out_of_the_average():
    sheet = read(
        [row("A", {"1": 40}, 40), row("B", {}, None, "needs_manual_review")]
    )

    assert [c.value for c in sheet[3]] == ["B", None, None, None, "Needs manual review"]
    assert [c.value for c in sheet[4]] == ["Class average", 40, None, 40, None]


def test_a_name_that_looks_like_a_formula_stays_text():
    cell = read([row("=1+1", {"1": 1, "2": 1}, 2)])["A2"]

    assert (cell.value, cell.data_type) == ("=1+1", "s")
