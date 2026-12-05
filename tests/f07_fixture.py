# -*- coding: utf-8 -*-
"""INSP-景迈03 fixture helpers (未过偷开保温 scenario)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from db import connect, ensure_db, now_iso  # noqa: E402
from services import can_svc, incu_svc, insp_svc  # noqa: E402

BATCH = "BATCH-景迈03"
INSP = "INSP-景迈03"
RACE_BATCH = "BATCH-那卡07"
RACE_BATCH_PASS = "BATCH-勐宋05"


def _purge(batch_no: str) -> None:
    ensure_db()
    with connect() as conn:
        for table in ("qc_inspection", "hold_incubation", "hold_incubation_shadow"):
            try:
                conn.execute(f"DELETE FROM {table} WHERE batch_no=?", (batch_no,))
            except Exception:
                # pre-fix schema has no shadow table yet
                pass
        conn.execute("DELETE FROM audit_log WHERE detail LIKE ?", (f"%{batch_no}%",))
        conn.execute("DELETE FROM can_batch WHERE batch_no=?", (batch_no,))
        conn.commit()


def prepare(batch_no: str = BATCH, insp_status: str | None = "未过") -> dict:
    """Reset scenario rows, then create the canning batch and inspection rail."""
    _purge(batch_no)
    can = can_svc.create_item(
        {"batch_no": batch_no, "sku": "景迈晒青", "qty": 600, "status": "齐套"},
        "fixture",
    )
    insp = None
    if insp_status is not None:
        insp = insp_svc.create_item(
            {
                "insp_no": INSP if batch_no == BATCH else f"INSP-{batch_no}",
                "batch_no": batch_no,
                "sample_n": 12,
                "status": insp_status,
                "note": "fixture",
            },
            "fixture",
        )
    return {"can": can, "insp": insp}


def insert_incu_direct(batch_no: str = BATCH, status: str = "进行中", incu_no: str = "HB-景迈03") -> int:
    """Legacy illicit open: lands on the old track and is double-written into the shadow register."""
    ts = now_iso()
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO hold_incubation(incu_no, batch_no, hours_48, status, note, actor, created_at, updated_at,"
            " rail, insp_fingerprint, insp_ref, reject_reason)"
            " VALUES (?,?,?,?,?,?,?,?, '', '', '', '')",
            (incu_no, batch_no, 48.0, status, "历史入账", "试验员旧", ts, ts),
        )
        leg_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO hold_incubation_shadow(leg_id, incu_no, batch_no, hours_48, status, note, actor,"
            " created_at, updated_at, archived_at, archived_by, readonly, insp_fingerprint)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,1,'')",
            (leg_id, incu_no, batch_no, 48.0, status, "历史入账", "试验员旧", ts, ts, ts, "fixture"),
        )
        conn.commit()
        return leg_id


def count_in_progress(batch_no: str) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) c FROM hold_incubation WHERE batch_no=? AND status='进行中'",
            (batch_no,),
        ).fetchone()
        return int(row["c"])


def count_rows(table: str, batch_no: str) -> int:
    with connect() as conn:
        try:
            row = conn.execute(f"SELECT COUNT(*) c FROM {table} WHERE batch_no=?", (batch_no,)).fetchone()
        except Exception:
            return 0
        return int(row["c"])


def insert_incu_row_status_only(incu_no: str, status: str, batch_no: str = BATCH) -> int:
    """Insert a formal-rail row with an arbitrary non-进行中 status."""
    ts = now_iso()
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO hold_incubation(incu_no, batch_no, hours_48, status, note, actor, created_at, updated_at,"
            " rail, insp_fingerprint, insp_ref, reject_reason)"
            " VALUES (?,?,?,?,?,?,?,?, 'formal', 'fp-x', '', '')",
            (incu_no, batch_no, 48.0, status, "fixture", "fixture", ts, ts),
        )
        conn.commit()
        return int(cur.lastrowid)


def list_all_rows() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM hold_incubation").fetchall()]


def make_payload(batch_no: str = BATCH, incu_no: str = "HB-景迈03-开验", status: str = "进行中", rail: str | None = "formal") -> dict:
    payload = {
        "incu_no": incu_no,
        "batch_no": batch_no,
        "hours_48": 48,
        "status": status,
        "note": "开验",
    }
    if rail is not None:
        payload["rail"] = rail
    return payload
