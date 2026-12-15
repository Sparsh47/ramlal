import os
from datetime import date

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

HEADERS = ["Score", "Auto Apply Ready", "Scored On", "Title", "Company", "Reasons", "URL", "Date Found"]


def _read_urls(sheet) -> set[str]:
    rows = sheet.iter_rows(values_only=True)
    headers = next(rows, ())
    if "URL" not in headers:
        return set()
    index = headers.index("URL")
    return {str(row[index]).strip() for row in rows if row[index]}


def get_existing_urls(filename: str = "jobs.xlsx") -> set[str]:
    """Returns a set of URLs already present in the Excel file."""
    if not os.path.exists(filename):
        return set()
    workbook = openpyxl.load_workbook(filename, read_only=True)
    try:
        if "Job Listings" not in workbook.sheetnames:
            return set()
        return _read_urls(workbook["Job Listings"])
    finally:
        workbook.close()


def save_to_excel(jobs: list[dict], filename: str = "jobs.xlsx"):
    if os.path.exists(filename):
        workbook = openpyxl.load_workbook(filename)
    else:
        workbook = openpyxl.Workbook()
        workbook.active.title = "Job Listings"

    if "Job Listings" not in workbook.sheetnames:
        workbook.create_sheet("Job Listings")
    sheet = workbook["Job Listings"]
    if sheet.max_row == 1 and sheet.cell(1, 1).value is None:
        for index, header in enumerate(HEADERS, 1):
            sheet.cell(1, index, header).font = openpyxl.styles.Font(bold=True)
    headers = [cell.value for cell in sheet[1]]
    if "URL" not in headers:
        raise ValueError("Missing URL column in Job Listings")

    green = openpyxl.styles.PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
    yellow = openpyxl.styles.PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid")
    existing_urls = _read_urls(sheet)
    added_count = 0
    for job in jobs:
        url = str(job.get("url") or "").strip()
        if not url or url in existing_urls:
            continue
        auto_ready = job.get("auto_apply_ready") is True
        row = {
            "Score": job.get("score"),
            "Auto Apply Ready": "✅ Yes" if auto_ready else "❌ Manual",
            "Scored On": job.get("scored_on", "unknown"),
            "Title": job.get("title"),
            "Company": job.get("company"),
            "Reasons": job.get("reasons"),
            "URL": url,
            "Date Found": str(date.today()),
        }
        index = sheet.max_row + 1
        for column, header in enumerate(headers, 1):
            cell = sheet.cell(index, column)
            value = row.get(header)
            if isinstance(value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
                cell.data_type = "s"  # External listings are text, even when prefixed with '='.
            else:
                cell.value = value
            cell.fill = green if auto_ready else yellow
        existing_urls.add(url)
        added_count += 1

    for column in sheet.columns:
        max_len = max(len(str(cell.value or "")) for cell in column)
        sheet.column_dimensions[column[0].column_letter].width = min(max_len + 2, 60)

    workbook.save(filename)
    print(f"Appended {added_count} new jobs to {filename}")
