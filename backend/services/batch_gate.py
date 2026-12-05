# -*- coding: utf-8 -*-
"""杀菌釜联读：跨表只读拼装 + 商检/保温放行裁定。"""
from __future__ import annotations

import hashlib
from typing import Any

from db import connect
from services.retort_rules import readiness_from_snapshot

# 保温承接轨：formal 为商检合格后切流锁定的正式集合轨；legacy 为切流前旧轨，只读。
RAILS = ("formal", "legacy")
OPEN_STATUS = "进行中"
INSP_PASS = "已过"


def _row(conn, sql: str, args: tuple = ()) -> Any:
    return conn.execute(sql, args).fetchone()


def insp_fingerprint(insp: dict[str, Any] | None) -> str:
    """商检判定档指纹：绑 insp_no/结论/样数/更新时间，任一变即失效。"""
    if not insp:
        return "none"
    raw = "|".join(str(insp.get(k) or "") for k in ("insp_no", "status", "sample_n", "updated_at", "batch_no"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def insp_state(conn, batch_no: str) -> dict[str, Any]:
    row = _row(conn, "SELECT * FROM qc_inspection WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
    insp = dict(row) if row else None
    status = str(insp.get("status") or "") if insp else ""
    passed = status == INSP_PASS
    reason = "" if passed else ("商检未过禁开保温试验" if insp else "无商检判定档，禁开保温试验")
    return {
        "insp": insp,
        "status": status,
        "passed": passed,
        "fingerprint": insp_fingerprint(insp),
        "reason": reason,
    }


def open_allowed(conn, batch_no: str) -> tuple[bool, dict[str, Any], str]:
    """开验裁定：商检必须已过；同批不得已有进行中票。"""
    st = insp_state(conn, batch_no)
    if not st["passed"]:
        return False, st, st["reason"]
    running = _row(
        conn,
        "SELECT * FROM hold_incubation WHERE batch_no=? AND status=? ORDER BY id LIMIT 1",
        (batch_no, OPEN_STATUS),
    )
    if running:
        return False, st, f"该装罐批已有进行中保温票 {running['incu_no']}，同窗开验只落一条"
    return True, st, ""


def snapshot(batch_no: str) -> dict[str, Any]:
    with connect() as conn:
        can = _row(conn, "SELECT * FROM can_batch WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        vent = _row(conn, "SELECT * FROM vent_seal WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        curve = _row(conn, "SELECT * FROM retort_curve WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        f0 = _row(conn, "SELECT * FROM f0_total WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        cool = _row(conn, "SELECT * FROM cool_depress WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        insp = _row(conn, "SELECT * FROM qc_inspection WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        incu = _row(
            conn,
            "SELECT * FROM hold_incubation WHERE batch_no=? AND rail='formal' ORDER BY id DESC LIMIT 1",
            (batch_no,),
        )
        cert = _row(conn, "SELECT * FROM out_cert WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
    snap = {
        "batch_no": batch_no,
        "can": dict(can) if can else None,
        "vent": dict(vent) if vent else None,
        "curve": dict(curve) if curve else None,
        "f0": dict(f0) if f0 else None,
        "cool": dict(cool) if cool else None,
        "insp": dict(insp) if insp else None,
        "incu": dict(incu) if incu else None,
        "cert": dict(cert) if cert else None,
    }
    snap["readiness"] = readiness_from_snapshot(snap)
    return snap


def triage() -> dict[str, Any]:
    hints: list[dict[str, str]] = []

    def add(kind: str, ref: str, text: str) -> None:
        if any(h["kind"] == kind and h["ref"] == ref for h in hints):
            return
        hints.append({"kind": kind, "ref": ref, "text": text})

    with connect() as conn:
        for row in conn.execute("SELECT * FROM can_batch WHERE status='草稿'").fetchall():
            add("装罐草稿", row["batch_no"], "草稿装罐不得开排气封口")
        for row in conn.execute("SELECT * FROM vent_seal WHERE status='试排'").fetchall():
            add("试排", row["batch_no"], "试排禁开杀菌曲线")
        for row in conn.execute("SELECT * FROM retort_curve WHERE status='杀菌中'").fetchall():
            add("杀菌中", row["batch_no"], "杀菌进行中禁改目标温度工艺档")
        for row in conn.execute("SELECT * FROM retort_curve WHERE status!='已闭档'").fetchall():
            if row["status"] == "杀菌中":
                continue
            add("曲线未闭", row["batch_no"], "曲线未闭禁累计 F0")
        for row in conn.execute("SELECT * FROM f0_total WHERE status!='已达标'").fetchall():
            add("F0未达", row["batch_no"], "F0 未达禁开冷却减压")
        for row in conn.execute("SELECT * FROM cool_depress WHERE status!='已稳温'").fetchall():
            add("冷却未稳", row["batch_no"], "冷却未稳禁商检抽样")
        for row in conn.execute("SELECT * FROM qc_inspection WHERE status!='已过'").fetchall():
            add("商检未过", row["batch_no"], "商检未过禁开保温试验")
        # 无商检档却已有保温票：未过偷开验，必须见红
        for row in conn.execute(
            "SELECT * FROM hold_incubation WHERE batch_no NOT IN"
            " (SELECT batch_no FROM qc_inspection WHERE status='已过')"
        ).fetchall():
            add("未过偷开验", row["batch_no"], "保温票缺商检已过判定档，须封存待核")
        for row in conn.execute("SELECT * FROM hold_incubation WHERE status='失败'").fetchall():
            add("保温失败", row["batch_no"], "保温失败禁签发合格单")
        for row in conn.execute("SELECT * FROM hold_incubation_shadow").fetchall():
            add("旧影封存", row["batch_no"], "旁层旧影只读，现行保温簿改读新集")
        for row in conn.execute("SELECT * FROM out_cert WHERE status='草稿'").fetchall():
            add("草稿合格单", row["cert_no"], "草稿合格单不得冒充已签发")
        for row in conn.execute("SELECT * FROM out_cert WHERE status='已签发'").fetchall():
            add("已签发", row["cert_no"], "已签发禁回改草稿合格单")
    return {"count": len(hints), "items": hints[:80]}


def board() -> dict[str, Any]:
    with connect() as conn:
        batches = conn.execute("SELECT batch_no, status FROM can_batch ORDER BY id").fetchall()
    cards = []
    for p in batches:
        snap = snapshot(p["batch_no"])
        cards.append(
            {
                "batch_no": p["batch_no"],
                "status": p["status"],
                "blocked_count": snap["readiness"]["blocked_count"],
                "summary_zh": snap["readiness"]["summary_zh"],
            }
        )
    return {"count": len(cards), "items": cards}
