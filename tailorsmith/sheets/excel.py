"""The tracker as an Excel workbook (also opens in LibreOffice, Numbers and Google Sheets)."""
from __future__ import annotations

import os

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from ..store import STATUSES
from ..util import clean_cell
from . import BOXES, COLUMNS, WIDTH

HEAD, MINE = PatternFill("solid", fgColor="1F3A5F"), PatternFill("solid", fgColor="FFF8E1")
YOURS = ("Tailor", "Status", "Notes", "Restore")


class Locked(Exception):
    hint = "the file is open in Excel, so it was not updated. Nothing is lost: close it and run `tailorsmith sync`"


class Excel:
    name = "excel"

    def __init__(self, cfg):
        self.path = cfg.excel
        self.label = str(self.path)

    def read(self) -> dict:
        if not self.path.exists():
            return {}
        wb = load_workbook(self.path, read_only=True, data_only=True)
        out = {}
        try:
            for tab in COLUMNS:
                if tab not in wb.sheetnames:
                    continue
                it = wb[tab].iter_rows(values_only=True)
                head = [str(h or "").strip() for h in next(it, [])]
                out[tab] = [dict(zip(head, row)) for row in it if any(v not in (None, "") for v in row)]
        finally:
            wb.close()
        return out

    def write(self, tables: dict):
        wb = Workbook()
        wb.remove(wb.active)
        for tab, cols in COLUMNS.items():
            ws, rows = wb.create_sheet(tab), tables.get(tab) or []
            ws.append(cols)
            for c in ws[1]:
                c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), HEAD, Alignment(vertical="center")
            for i, row in enumerate(rows, 2):
                for k, col in enumerate(cols, 1):
                    v, cell = row[col], ws.cell(i, k)
                    if col in BOXES:
                        cell.value = "x" if v else None
                        cell.alignment = Alignment(horizontal="center", vertical="top")
                    elif col == "Link" and str(v).startswith(("http://", "https://")):
                        cell.value, cell.hyperlink, cell.font = "Open", v, Font(color="1155CC", underline="single")
                    elif isinstance(v, str):
                        cell.value = clean_cell(v)
                        cell.data_type = "s"        # text stays text: a title that begins with "=" is never a formula
                    else:
                        cell.value = v
                    if col not in BOXES:
                        cell.alignment = Alignment(vertical="top", wrap_text=col in ("Title", "Check first", "Why", "Because", "Notes", "Location"))
                    if col in YOURS:
                        cell.fill = MINE
            for k, col in enumerate(cols, 1):
                ws.column_dimensions[get_column_letter(k)].width = WIDTH[col]
            ws.freeze_panes = "A2"
            last = max(len(rows) + 1, 2)
            ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{last}"
            for col, values in (("Status", ",".join(STATUSES)), ("Tailor", "x"), ("Restore", "x")):
                if col in cols:
                    dv = DataValidation(type="list", formula1=f'"{values}"', allow_blank=True)
                    ws.add_data_validation(dv)
                    letter = get_column_letter(cols.index(col) + 1)
                    dv.add(f"{letter}2:{letter}{last}")
            if "Status" in cols:
                s = get_column_letter(cols.index("Status") + 1)
                rng = f"A2:{get_column_letter(len(cols))}{last}"
                for word, color in (("Tailored", "D9EAD3"), ("Picked", "FFF2CC"), ("Tailoring", "FFF2CC"), ("Skipped", "EEEEEE")):
                    ws.conditional_formatting.add(rng, FormulaRule(formula=[f'${s}2="{word}"'], fill=PatternFill("solid", bgColor=color)))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"~{self.path.stem}.tmp.xlsx")
        try:
            wb.save(tmp)
            os.replace(tmp, self.path)
        except PermissionError as e:
            tmp.unlink(missing_ok=True)
            raise Locked() from e
