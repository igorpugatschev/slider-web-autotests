#!/usr/bin/env python3
"""Экспорт allure-results в xlsx."""

import json
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

REPO_ROOT = Path(__file__).parent.parent
ALLURE_DIR = REPO_ROOT / "allure-results"
OUTPUT_DIR = REPO_ROOT / "reports"

HEADER_FILL = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True)
STATUS_COLORS = {
    "passed": "C6EFCE",
    "failed": "FFC7CE",
    "broken": "FFC7CE",
    "skipped": "FFEB9C",
    "unknown": "D9D9D9",
}


def main():
    if not ALLURE_DIR.exists():
        print("allure-results/ не найдена")
        return

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    results = []
    for f in sorted(ALLURE_DIR.glob("*-result.json")):
        data = json.loads(f.read_text())
        results.append(
            {
                "name": data.get("name", ""),
                "status": data.get("status", "unknown"),
                "fullName": data.get("fullName", ""),
                "start": datetime.fromtimestamp(
                    data.get("start", 0) / 1000
                ).strftime("%Y-%m-%d %H:%M:%S")
                if data.get("start")
                else "",
                "stop": datetime.fromtimestamp(
                    data.get("stop", 0) / 1000
                ).strftime("%Y-%m-%d %H:%M:%S")
                if data.get("stop")
                else "",
                "duration_ms": (data.get("stop", 0) - data.get("start", 0)),
            }
        )

    wb = Workbook()
    ws = wb.active
    ws.title = "Allure Results"

    headers = ["Name", "Status", "Full Name", "Start", "Stop", "Duration (ms)"]
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT

    for row, r in enumerate(results, 2):
        ws.cell(row=row, column=1, value=r["name"])
        status_cell = ws.cell(row=row, column=2, value=r["status"])
        color = STATUS_COLORS.get(r["status"], "D9D9D9")
        status_cell.fill = PatternFill(
            start_color=color, end_color=color, fill_type="solid"
        )
        ws.cell(row=row, column=3, value=r["fullName"])
        ws.cell(row=row, column=4, value=r["start"])
        ws.cell(row=row, column=5, value=r["stop"])
        ws.cell(row=row, column=6, value=r["duration_ms"])

    ws.column_dimensions["A"].width = 50
    ws.column_dimensions["B"].width = 10
    ws.column_dimensions["C"].width = 80
    ws.column_dimensions["D"].width = 20
    ws.column_dimensions["E"].width = 20
    ws.column_dimensions["F"].width = 15

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = OUTPUT_DIR / f"allure_export_{timestamp}.xlsx"
    wb.save(out_path)

    total = len(results)
    passed = sum(1 for r in results if r["status"] == "passed")
    failed = sum(1 for r in results if r["status"] == "failed")
    skipped = sum(1 for r in results if r["status"] == "skipped")

    print(f"Allure → xlsx: {out_path}")
    print(f"  Total: {total}, Passed: {passed}, Failed: {failed}, Skipped: {skipped}")


if __name__ == "__main__":
    main()
