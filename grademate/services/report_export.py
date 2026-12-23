"""Build the class report as a formatted Excel workbook."""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
AVERAGE_FILL = PatternFill("solid", fgColor="DDEBF7")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
MAX_WIDTH = 40


def _number(value):
    """Return the value as a number, or None when there is no score yet."""
    return None if value in (None, "") else float(value)


def build_report_xlsx(criteria: list[tuple[str, str, float]], rows: list[dict]) -> bytes:
    """Return an .xlsx file with one row per student and a class average.

    criteria: (criterion id as text, name, max points) in rubric order.
    rows: dicts with "student", "scores" (criterion id -> score), "total" and "status".
    """
    header = ["Student", *(f"{name} (max {points:g})" for _, name, points in criteria)]
    header += ["Total", "Status"]
    table = [
        [
            row["student"],
            *(_number(row["scores"].get(key)) for key, _, _ in criteria),
            _number(row["total"]),
            row["status"].replace("_", " ").capitalize(),
        ]
        for row in rows
    ]

    average = ["Class average"]
    for column in range(1, len(header) - 1):
        values = [line[column] for line in table if line[column] is not None]
        average.append(round(sum(values) / len(values), 2) if values else None)
    average.append(None)

    sheet_rows = [header, *table, average]
    book = Workbook()
    sheet = book.active
    sheet.title = "Report"

    for r, line in enumerate(sheet_rows, start=1):
        for c, value in enumerate(line, start=1):
            cell = sheet.cell(row=r, column=c, value=value)
            if isinstance(value, str):
                cell.data_type = "s"  # a name like "=1+1" is text, never a formula
            cell.border = BORDER
            cell.alignment = Alignment(
                horizontal="left" if c == 1 else "center", vertical="center", wrap_text=r == 1
            )
            if r == 1:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = HEADER_FILL
            elif r == len(sheet_rows):
                cell.font = Font(bold=True)
                cell.fill = AVERAGE_FILL
            elif c == len(header) - 1:
                cell.font = Font(bold=True)

    for c in range(1, len(header) + 1):
        longest = max(len(str(line[c - 1] or "")) for line in sheet_rows)
        sheet.column_dimensions[get_column_letter(c)].width = min(longest + 4, MAX_WIDTH)
    sheet.row_dimensions[1].height = 32
    sheet.freeze_panes = "B2"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True

    output = BytesIO()
    book.save(output)
    return output.getvalue()
