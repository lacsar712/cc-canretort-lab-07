# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("CANRETORT_DATA") or "/data")
DB_PATH = DATA / "canretort.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS can_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_no TEXT NOT NULL, sku TEXT NOT NULL, qty REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS vent_seal(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  vent_no TEXT NOT NULL, batch_no TEXT NOT NULL, seal_bar REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS retort_curve(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  curve_no TEXT NOT NULL, batch_no TEXT NOT NULL, target_c REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS f0_total(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  f0_no TEXT NOT NULL, batch_no TEXT NOT NULL, f0_min REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS cool_depress(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cool_no TEXT NOT NULL, batch_no TEXT NOT NULL, psi_end REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS qc_inspection(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  insp_no TEXT NOT NULL, batch_no TEXT NOT NULL, sample_n REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS hold_incubation(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  incu_no TEXT NOT NULL, batch_no TEXT NOT NULL, hours_48 REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT,
  rail TEXT NOT NULL DEFAULT '',
  insp_fingerprint TEXT NOT NULL DEFAULT '',
  insp_ref TEXT NOT NULL DEFAULT '',
  reject_reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS hold_incubation_shadow(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  leg_id INTEGER NOT NULL, incu_no TEXT NOT NULL, batch_no TEXT NOT NULL,
  hours_48 REAL NOT NULL, status TEXT NOT NULL, note TEXT, actor TEXT,
  created_at TEXT, updated_at TEXT,
  archived_at TEXT NOT NULL DEFAULT '', archived_by TEXT NOT NULL DEFAULT '',
  readonly INTEGER NOT NULL DEFAULT 1,
  insp_fingerprint TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS hold_incu_lock(
  batch_no TEXT PRIMARY KEY, holder TEXT NOT NULL, acquired_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS out_cert(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cert_no TEXT NOT NULL, batch_no TEXT NOT NULL, f0_ref TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


NEW_COLUMNS = {
    "hold_incubation": [
        ("rail", "TEXT NOT NULL DEFAULT ''"),
        ("insp_fingerprint", "TEXT NOT NULL DEFAULT ''"),
        ("insp_ref", "TEXT NOT NULL DEFAULT ''"),
        ("reject_reason", "TEXT NOT NULL DEFAULT ''"),
    ],
}


def _migrate(conn: sqlite3.Connection) -> None:
    """Idempotent: add guard columns, archive illicit in-progress rows, add unique index."""
    for table, cols in NEW_COLUMNS.items():
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for name, ddl in cols:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
    # 旧影：同批多条进行中只留最早一条，其余封存进旁层
    dupes = conn.execute(
        "SELECT batch_no, MIN(id) AS keep FROM hold_incubation WHERE status='进行中'"
        " GROUP BY batch_no HAVING COUNT(*) > 1"
    ).fetchall()
    for d in dupes:
        for row in conn.execute(
            "SELECT * FROM hold_incubation WHERE batch_no=? AND status='进行中' AND id<>?",
            (d["batch_no"], d["keep"]),
        ).fetchall():
            conn.execute(
                "INSERT INTO hold_incubation_shadow(leg_id, incu_no, batch_no, hours_48, status, note, actor,"
                " created_at, updated_at, archived_at, archived_by, readonly, insp_fingerprint)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,1,'')",
                (row["id"], row["incu_no"], row["batch_no"], row["hours_48"], row["status"], row["note"],
                 row["actor"], row["created_at"], row["updated_at"], now_iso(), "migration"),
            )
            conn.execute("DELETE FROM hold_incubation WHERE id=?", (row["id"],))
    # 商检已过的旧行归正式集合轨；未过/无商检的旧行保持 rail=''，视为旧影候选
    conn.execute(
        "UPDATE hold_incubation SET rail='formal' WHERE rail='' AND batch_no IN"
        " (SELECT batch_no FROM qc_inspection WHERE status='已过')"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_hold_incubation_inprogress"
        " ON hold_incubation(batch_no) WHERE status='进行中'"
    )


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()