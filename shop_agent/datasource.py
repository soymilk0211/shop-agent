"""The shop's own tables (inventory, orders): CSV files by default, Google Sheets (read-only) when enabled."""
import csv
import io
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import httpx

from .config import env

TABLES = {
    "inventory": ("庫存表", ["sku", "name", "variant", "price", "stock", "restock_date", "note"]),
    "orders": ("訂單表", ["order_id", "customer_name", "phone_last4", "items", "total", "paid", "status",
                          "shipped_at", "carrier", "tracking_no", "updated_at"]),
}
DEFAULT_TABS = {"inventory": "inventory", "orders": "orders"}


class DataError(Exception):
    pass


@dataclass
class Table:
    name: str
    rows: list[dict]          # each row carries "_row": the 1-based spreadsheet row (header = 1)
    label: str                # e.g. 「庫存表 inventory.csv」
    synced: datetime
    cols: list[str] = field(default_factory=list)

    def cite(self, row: dict) -> str:
        return f"出處：{self.label} · 第 {row['_row']} 列（更新於 {self.synced:%m/%d %H:%M}）"


def _rows(name: str, records: list[list[str]]) -> tuple[list[dict], list[str]]:
    if not records:
        raise DataError("empty table")
    head = [h.strip().lstrip("﻿") for h in records[0]]
    missing = [c for c in TABLES[name][1] if c not in head]
    if missing:
        raise DataError("missing columns: " + ", ".join(missing))
    out = []
    for i, rec in enumerate(records[1:], start=2):
        if not any(c.strip() for c in rec):
            continue
        rec = list(rec) + [""] * (len(head) - len(rec))
        out.append({**{h: c.strip() for h, c in zip(head, rec)}, "_row": i})
    return out, head


def parse_csv(name: str, data: bytes) -> tuple[list[dict], list[str]]:
    try:
        return _rows(name, list(csv.reader(io.StringIO(data.decode("utf-8-sig")))))
    except UnicodeDecodeError as e:
        raise DataError("CSV must be UTF-8") from e
    except csv.Error as e:  # e.g. a single field larger than the parser limit
        raise DataError("CSV 格式無法解析") from e


class CsvDataSource:
    name = "csv"
    label = "CSV 檔"

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._cache: dict[str, tuple[tuple, Table]] = {}

    def path(self, name: str) -> Path:
        return self.folder / f"{name}.csv"

    def table(self, name: str) -> Table:
        p = self.path(name)
        try:
            st = p.stat()
        except OSError as e:
            raise DataError(f"{p.name} not found") from e
        key = (st.st_mtime_ns, st.st_size)  # re-read only when the file changed
        hit = self._cache.get(name)
        if not hit or hit[0] != key:
            rows, head = parse_csv(name, p.read_bytes())
            hit = (key, Table(name, rows, f"{TABLES[name][0]} {p.name}", datetime.fromtimestamp(st.st_mtime), head))
            self._cache[name] = hit
        return hit[1]


class GoogleSheetsDataSource:
    """Reads ranges with values.get. Public sheet: API key. Private sheet: service account (same env as the lead sink)."""
    name = "gsheets"
    label = "Google 試算表"

    def __init__(self, sheet_id: str, tabs: dict[str, str], api_key: str = ""):
        self.sheet_id, self.tabs, self.api_key = sheet_id, {**DEFAULT_TABS, **tabs}, api_key

    def table(self, name: str) -> Table:
        tab = self.tabs[name]
        url = f"https://sheets.googleapis.com/v4/spreadsheets/{self.sheet_id}/values/{quote(tab, safe='')}"
        params, headers = {}, {}
        if self.api_key:
            params["key"] = self.api_key
        else:
            try:
                from .pipeline import GoogleSheetsSink
                headers["Authorization"] = f"Bearer {GoogleSheetsSink()._token()}"
            except Exception as e:  # noqa: BLE001 - missing creds/library: report as a data problem, not a crash
                raise DataError("no credentials for Google Sheets") from e
        try:
            r = httpx.get(url, params=params, headers=headers, timeout=10)
            r.raise_for_status()
            values = r.json().get("values", [])
        except (httpx.HTTPError, ValueError) as e:
            raise DataError(type(e).__name__) from e  # never echo the URL/key
        rows, head = _rows(name, values)
        return Table(name, rows, f"{self.label}分頁「{tab}」", datetime.now(), head)


def data_dir(db, profile: str) -> Path:
    base = Path(env("DATA_DIR")) if env("DATA_DIR") else (Path(db.path).parent if db.path != ":memory:" else Path("./data"))
    return base / profile


def settings(db) -> dict:
    return {"source": db.get("data_source") or env("DATA_SOURCE", "csv"),
            "sheet_id": db.get("data_sheet_id") or env("DATA_SHEET_ID"),
            "tab_inventory": db.get("data_tab_inventory") or env("DATA_SHEET_INVENTORY_TAB", DEFAULT_TABS["inventory"]),
            "tab_orders": db.get("data_tab_orders") or env("DATA_SHEET_ORDERS_TAB", DEFAULT_TABS["orders"]),
            "has_key": bool(env("DATA_SHEET_API_KEY")), "has_service_account": bool(env("GOOGLE_SERVICE_ACCOUNT_JSON"))}


_csv_sources: dict[str, CsvDataSource] = {}


def get(db):
    """The active source (cached per folder so the CSV mtime cache survives between requests)."""
    from . import profiles
    s = settings(db)
    if s["source"] == "gsheets" and s["sheet_id"]:
        return GoogleSheetsDataSource(s["sheet_id"], {"inventory": s["tab_inventory"], "orders": s["tab_orders"]},
                                      env("DATA_SHEET_API_KEY"))
    folder = data_dir(db, profiles.active(db))
    return _csv_sources.setdefault(str(folder), CsvDataSource(folder))
