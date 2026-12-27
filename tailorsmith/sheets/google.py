"""The tracker as a Google Sheet, through a service account (docs/google-sheet.md). Needs `pip install "tailorsmith[google]"`."""
from __future__ import annotations

from ..store import STATUSES
from . import BOXES, COLUMNS, WIDTH

API = "https://sheets.googleapis.com/v4/spreadsheets/"
SCOPE = "https://www.googleapis.com/auth/spreadsheets"


class SheetError(Exception):
    pass


def cell(col, v) -> dict:
    """One typed cell. Text is sent as text, so a title that begins with "=" is never a formula."""
    if col in BOXES:
        return {"userEnteredValue": {"boolValue": bool(v)}}
    if v is None or v == "":
        return {}
    if isinstance(v, (int, float)):
        return {"userEnteredValue": {"numberValue": v}}
    if col == "Link" and str(v).startswith(("http://", "https://")):
        safe = str(v).replace('"', "%22")
        return {"userEnteredValue": {"formulaValue": f'=HYPERLINK("{safe}","Open")'}}
    return {"userEnteredValue": {"stringValue": str(v)[:45000]}}


class GoogleSheet:
    name = "google"

    def __init__(self, cfg, session=None):
        g = cfg.tracker["google_sheet"]
        self.id = str(g["sheet_id"] or "").strip()
        if "/d/" in self.id:                 # the whole address was pasted
            self.id = self.id.split("/d/", 1)[1].split("/", 1)[0]
        self.label = f"Google Sheet https://docs.google.com/spreadsheets/d/{self.id}"
        self.key, self._s = cfg.path(g["credentials"]), session

    def session(self):
        if self._s is None:
            if not self.id:
                raise SheetError("tracker.google_sheet.sheet_id is empty")
            if not self.key.exists():
                raise SheetError(f"no key file at {self.key}; see docs/google-sheet.md")
            try:
                from google.auth.transport.requests import AuthorizedSession
                from google.oauth2.service_account import Credentials
            except ImportError:
                raise SheetError('run: pip install "tailorsmith[google]" (or: pip install google-auth)')
            self._s = AuthorizedSession(Credentials.from_service_account_file(str(self.key), scopes=[SCOPE]))
        return self._s

    def call(self, method, path, **kw):
        r = self.session().request(method, API + self.id + path, timeout=90, **kw)
        if r.status_code != 200:
            try:
                msg = r.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                msg = r.text[:200]
            hint = " Share the Sheet with the client_email in your key file, as Editor." if r.status_code == 403 else ""
            raise SheetError(f"HTTP {r.status_code}: {msg}.{hint}")
        return r.json()

    def tabs(self) -> dict:
        d = self.call("GET", "?fields=sheets.properties(sheetId,title,gridProperties)")
        return {s["properties"]["title"]: s["properties"] for s in d.get("sheets", [])}

    def read(self) -> dict:
        have = [t for t in COLUMNS if t in self.tabs()]
        if not have:
            return {}
        d = self.call("GET", "/values:batchGet", params=[("ranges", f"'{t}'") for t in have] + [("valueRenderOption", "UNFORMATTED_VALUE")])
        out = {}
        for tab, vr in zip(have, d.get("valueRanges", [])):
            rows = vr.get("values") or [[]]
            head = [str(h).strip() for h in rows[0]]
            out[tab] = [dict(zip(head, r + [""] * (len(head) - len(r)))) for r in rows[1:] if any(str(v).strip() for v in r)]
        return out

    def write(self, tables: dict):
        have = self.tabs()
        new = [t for t in COLUMNS if t not in have]
        if new:
            self.call("POST", ":batchUpdate", json={"requests": [{"addSheet": {"properties": {"title": t}}} for t in new]})
            have = self.tabs()
        req = []
        for tab, cols in COLUMNS.items():
            p, rows = have[tab], tables.get(tab) or []
            sid, n = p["sheetId"], len(rows) + 1
            grid = p.get("gridProperties", {})
            need_r, need_c = max(n + 20, 50), max(len(cols), grid.get("columnCount", 0))
            if grid.get("rowCount", 0) < n or grid.get("columnCount", 0) < len(cols):
                req.append({"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {"rowCount": need_r, "columnCount": need_c}},
                                                      "fields": "gridProperties.rowCount,gridProperties.columnCount"}})
            data = [{"values": [{"userEnteredValue": {"stringValue": c}} for c in cols]}] + [{"values": [cell(c, r[c]) for c in cols]} for r in rows]
            full = max(n, grid.get("rowCount", 0))
            whole = {"sheetId": sid, "startRowIndex": 0, "startColumnIndex": 0, "endColumnIndex": len(cols)}
            for at in range(0, n, 1000):
                part = data[at:at + 1000]
                req.append({"updateCells": {"rows": part, "fields": "userEnteredValue", "start": {"sheetId": sid, "rowIndex": at, "columnIndex": 0}}})
            if full > n:      # rows of an earlier, longer list
                req.append({"updateCells": {"range": {**whole, "startRowIndex": n, "endRowIndex": full}, "fields": "userEnteredValue,dataValidation"}})
            req += self._boxes(sid, cols, n)
            if tab in new:
                req += self._look(sid, cols)
        for i in range(0, len(req), 40):
            self.call("POST", ":batchUpdate", json={"requests": req[i:i + 40]})

    @staticmethod
    def _boxes(sid, cols, n):
        """Tick boxes and the status list, on the filled rows only."""
        out = []
        for col in ("Tailor", "Restore", "Status"):
            if col in cols and n > 1:
                k = cols.index(col)
                cond = {"type": "BOOLEAN"} if col in BOXES else {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": s} for s in STATUSES]}
                out.append({"setDataValidation": {"range": {"sheetId": sid, "startRowIndex": 1, "endRowIndex": n, "startColumnIndex": k, "endColumnIndex": k + 1},
                                                  "rule": {"condition": cond, "strict": col in BOXES, "showCustomUi": True}}})
        return out

    @staticmethod
    def _look(sid, cols):
        """First write of a tab only: after that the look is yours."""
        dark = {"red": 0.12, "green": 0.23, "blue": 0.37}
        out = [{"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": 1}}, "fields": "gridProperties.frozenRowCount"}},
               {"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1}, "fields": "userEnteredFormat(backgroundColor,textFormat)",
                               "cell": {"userEnteredFormat": {"backgroundColor": dark, "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}}}}},
               {"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 1}, "fields": "userEnteredFormat(verticalAlignment,wrapStrategy)",
                               "cell": {"userEnteredFormat": {"verticalAlignment": "TOP", "wrapStrategy": "CLIP"}}}}]
        for k, c in enumerate(cols):
            out.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": k, "endIndex": k + 1},
                                                      "properties": {"pixelSize": WIDTH[c] * 7 + 10}, "fields": "pixelSize"}})
        if "Status" in cols:
            s = chr(65 + cols.index("Status"))
            for word, rgb in (("Tailored", (0.85, 0.92, 0.83)), ("Picked", (1, 0.95, 0.8)), ("Tailoring", (1, 0.95, 0.8)), ("Skipped", (0.93, 0.93, 0.93))):
                out.append({"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [{"sheetId": sid, "startRowIndex": 1}], "booleanRule": {
                    "condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": f'=${s}2="{word}"'}]},
                    "format": {"backgroundColor": dict(zip(("red", "green", "blue"), rgb))}}}}})
        return out
