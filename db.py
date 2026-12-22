import os
import sqlite3
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import re

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "invoice.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,

    file_name           TEXT    NOT NULL,
    file_hash           TEXT    NOT NULL UNIQUE,
    file_size           INTEGER NOT NULL,

    invoice_num         TEXT,
    invoice_date        TEXT,
    invoice_type        TEXT,
    invoice_tag         TEXT,
    seller_name         TEXT,
    buyer_name          TEXT,
    buyer_tax_num       TEXT,

    total_cents         INTEGER,
    tax_cents           INTEGER,
    amount_ex_tax_cents INTEGER,

    status              TEXT    NOT NULL DEFAULT 'ok',
    error_msg           TEXT,
    warnings            TEXT,
    raw_json            TEXT,
    log_id              TEXT,
    created_at          TEXT    NOT NULL
);
"""

COLUMNS = [
    "file_name", "file_hash", "file_size",
    "invoice_num", "invoice_date", "invoice_type", "invoice_tag",
    "seller_name", "buyer_name", "buyer_tax_num",
    "total_cents", "tax_cents", "amount_ex_tax_cents",
    "status", "error_msg", "warnings", "raw_json", "log_id", "created_at",
]


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(SCHEMA)
        _migrate(conn)


def _migrate(conn) -> None:
    """老库补列：表已存在时 CREATE TABLE IF NOT EXISTS 不会生效，只能 ALTER。"""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(invoices)")}
    if "warnings" not in columns:
        conn.execute("ALTER TABLE invoices ADD COLUMN warnings TEXT")


def yuan_to_cents(value: str) -> int | None:
    """'21.09' -> 2109；空值或非法 -> None"""
    if not value:
        return None
    try:
        amount = Decimal(str(value).strip()) * 100
        return int(amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None


def parse_date(value: str) -> str | None:
    """'2026年12月18日' / '2026-12-18' / '2026/12/18' -> '2026-12-18'"""
    match = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", value or "")
    if not match:
        return None
    year, month, day = match.groups()
    return f"{year}-{int(month):02d}-{int(day):02d}"


def find_by_hash(file_hash: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM invoices WHERE file_hash = ?", (file_hash,)
        ).fetchone()
    return dict(row) if row else None


def _save(values: dict) -> None:
    """按 file_hash 决定插入还是更新。"""
    with get_conn() as conn:
        exists = conn.execute(
            "SELECT id FROM invoices WHERE file_hash = ?", (values["file_hash"],)
        ).fetchone()

        if exists:
            sets = ", ".join(f"{c} = ?" for c in COLUMNS if c != "file_hash")
            params = [values[c] for c in COLUMNS if c != "file_hash"]
            conn.execute(
                f"UPDATE invoices SET {sets} WHERE file_hash = ?",
                params + [values["file_hash"]],
            )
        else:
            placeholders = ", ".join("?" * len(COLUMNS))
            conn.execute(
                f"INSERT INTO invoices ({', '.join(COLUMNS)}) VALUES ({placeholders})",
                [values[c] for c in COLUMNS],
            )


def save_ok(file_hash, file_name, file_size, fields, raw_json, log_id,
            warnings: str = "", status: str = "ok") -> None:
    """识别成功：写入结构化字段。"""
    from datetime import datetime

    values = {
        "file_name": file_name,
        "file_hash": file_hash,
        "file_size": file_size,
        "invoice_num": fields.get("InvoiceNum", ""),
        "invoice_date": parse_date(fields.get("InvoiceDate", "")),
        "invoice_type": fields.get("InvoiceType", ""),
        "invoice_tag": fields.get("InvoiceTag", ""),
        "seller_name": fields.get("SellerName", ""),
        "buyer_name": fields.get("PurchaserName", ""),
        "buyer_tax_num": fields.get("PurchaserRegisterNum", ""),
        "total_cents": yuan_to_cents(fields.get("AmountInFiguers", "")),
        "tax_cents": yuan_to_cents(fields.get("TotalTax", "")),
        "amount_ex_tax_cents": yuan_to_cents(fields.get("TotalAmount", "")),
        "status": status,
        "error_msg": "",
        "warnings": warnings,
        "raw_json": raw_json,
        "log_id": log_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    _save(values)


def save_failed(file_hash, file_name, file_size, error_msg) -> None:
    """识别失败：仍然留一条记录，标记 status='failed'。"""
    from datetime import datetime

    previous = find_by_hash(file_hash) or {}
    values = {
        "file_name": file_name,
        "file_hash": file_hash,
        "file_size": file_size,
        "invoice_num": previous.get("invoice_num", ""),
        "invoice_date": previous.get("invoice_date"),
        "invoice_type": previous.get("invoice_type", ""),
        "invoice_tag": previous.get("invoice_tag", ""),
        "seller_name": previous.get("seller_name", ""),
        "buyer_name": previous.get("buyer_name", ""),
        "buyer_tax_num": previous.get("buyer_tax_num", ""),
        "total_cents": previous.get("total_cents"),
        "tax_cents": previous.get("tax_cents"),
        "amount_ex_tax_cents": previous.get("amount_ex_tax_cents"),
        "status": "failed",
        "error_msg": str(error_msg)[:500],
        "warnings": previous.get("warnings", ""),
        "raw_json": previous.get("raw_json", ""),
        "log_id": previous.get("log_id", ""),
        "created_at": previous.get("created_at") or datetime.now().isoformat(timespec="seconds"),
    }
    _save(values)


def list_invoices(limit: int = 20, offset: int = 0) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM invoices ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return [dict(r) for r in rows]


def stats(month: str) -> dict:
    """month 形如 '2026-12'。只统计识别成功的票（ok / warn）。"""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c, COALESCE(SUM(total_cents), 0) AS s "
            "FROM invoices WHERE status IN ('ok', 'warn')"
        ).fetchone()
        total_count, total_cents = row["c"], row["s"]

        row = conn.execute(
            "SELECT COUNT(*) AS c, COALESCE(SUM(total_cents), 0) AS s "
            "FROM invoices WHERE status IN ('ok', 'warn') AND substr(invoice_date, 1, 7) = ?",
            (month,),
        ).fetchone()
        month_count, month_cents = row["c"], row["s"]

        rows = conn.execute(
            "SELECT substr(invoice_date, 1, 7) AS m, "
            "       COUNT(*) AS c, COALESCE(SUM(total_cents), 0) AS s "
            "FROM invoices "
            "WHERE status IN ('ok', 'warn') AND invoice_date IS NOT NULL AND invoice_date <> '' "
            "GROUP BY m ORDER BY m DESC LIMIT 6"
        ).fetchall()
        by_month = [
            {"month": r["m"], "count": r["c"], "cents": r["s"]} for r in rows
        ]

    return {
        "total_count": total_count,
        "total_cents": total_cents,
        "month": month,
        "month_count": month_count,
        "month_cents": month_cents,
        "by_month": by_month,
    }


def rows_for_export() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM invoices WHERE status IN ('ok', 'warn') "
            "ORDER BY invoice_date ASC, id ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def count_invoices() -> int:
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]


if __name__ == "__main__":
    init_db()
    print("数据库文件：", DB_PATH)
    print("表已就绪，当前记录数：", count_invoices())

    print("\n金额转分：")
    for s in ["21.09", "0.61", "1234.5", "", "abc"]:
        print(f"  {s!r:10} -> {yuan_to_cents(s)}")

    print("\n日期归一：")
    for s in ["2026年12月18日", "2026-12-18", "2026/12/18", ""]:
        print(f"  {s!r:16} -> {parse_date(s)}")
