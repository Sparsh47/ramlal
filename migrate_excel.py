from datetime import date, datetime
from pathlib import Path

import openpyxl

from lib.db import save_to_db


def migrate_excel_to_db(filename: str = "jobs.xlsx"):
    if not Path(filename).is_file():
        print(f"File {filename} not found.")
        return

    workbook = openpyxl.load_workbook(filename, read_only=True, data_only=True)
    try:
        if "Job Listings" not in workbook.sheetnames:
            raise ValueError("Sheet 'Job Listings' missing")
        rows = workbook["Job Listings"].iter_rows(values_only=True)
        headers = next(rows, ())
        if not {"Score", "Title", "Company", "URL"}.issubset(headers):
            raise ValueError(f"Missing required headers. Found {headers}")

        listings = []
        for values in rows:
            row = dict(zip(headers, values))
            found = row.get("Date Found")
            if isinstance(found, (date, str)):
                try:
                    found = datetime.fromisoformat(str(found))
                except ValueError:
                    found = None
            listings.append({
                "score": row["Score"],
                "auto_apply_ready": "✅" in str(row.get("Auto Apply Ready")),
                "scored_on": row.get("Scored On"),
                "title": row["Title"],
                "company": row["Company"],
                "reasons": row.get("Reasons"),
                "url": row["URL"],
                "date_found": found if isinstance(found, datetime) else None,
            })
        return save_to_db(listings)
    finally:
        workbook.close()


if __name__ == "__main__":
    migrate_excel_to_db()
