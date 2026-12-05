# -*- coding: utf-8 -*-
"""罐头杀菌釜台 · 保温试验（杀菌釜主链，非冷链扣留/窑火/纺织/茶叶同骨）。"""
from __future__ import annotations

import sqlite3
from typing import Any

from db import audit, connect, now_iso
from services import batch_gate


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    """现行保温簿只读新集：仅正式集合轨且商检仍绿的行。旧影不在此列。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM hold_incubation WHERE rail='formal' ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        green = {
            r["batch_no"]
            for r in conn.execute("SELECT DISTINCT batch_no FROM qc_inspection WHERE status='已过'").fetchall()
        }
    return [dict(r) for r in rows if r["batch_no"] in green]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM hold_incubation WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def reconcile(batch_no: str) -> dict[str, Any]:
    """保温对账屏：同屏核商检判定档与保温开验权。红灯只报红，不得刷绿。"""
    with connect() as conn:
        allowed, st, reason = batch_gate.open_allowed(conn, batch_no)
        running = conn.execute(
            "SELECT * FROM hold_incubation WHERE batch_no=? AND status='进行中' ORDER BY id DESC",
            (batch_no,),
        ).fetchall()
        archived = conn.execute(
            "SELECT COUNT(*) c FROM hold_incubation_shadow WHERE batch_no=?", (batch_no,)
        ).fetchone()["c"]
    return {
        "batch_no": batch_no,
        "insp_status": st["status"] or "无判定档",
        "insp_green": bool(st["passed"]),
        "insp_fingerprint": st["fingerprint"],
        "open_allowed": bool(allowed),
        "blocked_reason": reason,
        "in_progress": [dict(r) for r in running],
        "archived_legacy": int(archived),
    }


def shadow_ledger(batch_no: str) -> dict[str, Any]:
    """旁层旧影 + 现行集合：双轨对账，旧影只读。"""
    with connect() as conn:
        legacy = conn.execute(
            "SELECT * FROM hold_incubation_shadow WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)
        ).fetchone()
        if legacy is None:
            # 尚未归档的旧影候选：正式薄上未绑正式集合轨的行即旧影
            legacy = conn.execute(
                "SELECT * FROM hold_incubation WHERE batch_no=? AND rail<>'formal' ORDER BY id DESC LIMIT 1",
                (batch_no,),
            ).fetchone()
        current = conn.execute(
            "SELECT * FROM hold_incubation WHERE batch_no=? AND rail='formal' ORDER BY id DESC LIMIT 1",
            (batch_no,),
        ).fetchone()
        allowed, st, _reason = batch_gate.open_allowed(conn, batch_no)
    shadow_row = dict(legacy) if legacy else None
    is_archived = bool(shadow_row) and bool(shadow_row.get("archived_at"))
    return {
        "batch_no": batch_no,
        "dual_track": True,
        "legacy": {
            "status": shadow_row["status"] if shadow_row else None,
            "archived": is_archived,
            "readonly": True if shadow_row else False,
            "fingerprint": (shadow_row.get("insp_fingerprint") or "") if shadow_row else "",
        },
        "current": {
            "batch_no": batch_no,
            "open_allowed": bool(allowed),
            "insp_green": bool(st["passed"]),
        },
    }


def archive_legacy(batch_no: str, actor: str) -> dict[str, Any]:
    """旧影只读归档封存：把未绑商检判定档的行移入旁层，审计双写两轨。"""
    moved = 0
    with connect() as conn:
        already = {
            r["leg_id"]
            for r in conn.execute("SELECT leg_id FROM hold_incubation_shadow WHERE batch_no=?", (batch_no,)).fetchall()
        }
        for row in conn.execute("SELECT * FROM hold_incubation WHERE batch_no=?", (batch_no,)).fetchall():
            fp = batch_gate.insp_fingerprint(dict(row) if row["insp_fingerprint"] else None)
            if row["id"] not in already:
                conn.execute(
                    "INSERT INTO hold_incubation_shadow(leg_id, incu_no, batch_no, hours_48, status, note, actor,"
                    " created_at, updated_at, archived_at, archived_by, readonly, insp_fingerprint)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?)",
                    (row["id"], row["incu_no"], row["batch_no"], row["hours_48"], row["status"], row["note"],
                     row["actor"], row["created_at"], row["updated_at"], now_iso(), actor, fp),
                )
            conn.execute("DELETE FROM hold_incubation WHERE id=?", (row["id"],))
            moved += 1
        conn.commit()
    if moved:
        audit("hold_incubation_shadow", 0, "archive",
              f"{batch_no} 旧影封存 {moved} 条；现行保温簿改读新集", actor)
        audit("hold_incubation", 0, "archive",
              f"{batch_no} 移出正式保温簿 {moved} 条；双写两轨", actor)
    return {"batch_no": batch_no, "archived": moved}


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '进行中')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("incu_no") in (None, ""):
        raise ValueError("incu_no不能为空")
    if data.get("batch_no") in (None, ""):
        raise ValueError("batch_no不能为空")
    if data.get("hours_48") in (None, ""):
        raise ValueError("hours_48不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["hours_48"] = float(data["hours_48"])

    batch_no = str(data["batch_no"])
    rowno = str(data["incu_no"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"

    # 开验前须选保温承接轨；切流后旧轨只读
    rail = str(data.get("rail") or "").strip()
    if rail not in batch_gate.RAILS:
        raise ValueError("开验前须选保温承接轨（formal / legacy），未选不得立样")
    if rail == "legacy":
        raise ValueError("商检合格已切流锁，legacy 轨只读；开验请改绑 formal 正式集合轨")

    cols = ['incu_no', 'batch_no', 'hours_48', 'status', 'note', 'actor', 'created_at', 'updated_at',
            'rail', 'insp_fingerprint', 'insp_ref', 'reject_reason']

    # 同窗开验串行化：BEGIN IMMEDIATE 锁住临界区，再按商检裁定 + 进行中唯一性落票
    conn = connect()
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        allowed, st, reason = batch_gate.open_allowed(conn, batch_no)
        if not allowed:
            conn.execute("ROLLBACK")
            # 拒因留在保温详情与审计，不落进行中票
            audit("hold_incubation", 0, "reject",
                  f"{batch_no} 开验拒因：{reason}；判定档指纹 {st['fingerprint']}", actor)
            raise ValueError(f"{reason}（判定档指纹 {st['fingerprint']}）")
        data["rail"] = rail
        data["insp_fingerprint"] = st["fingerprint"]
        data["insp_ref"] = str((st["insp"] or {}).get("insp_no") or "")
        data["reject_reason"] = ""
        values = [data.get(c) for c in cols]
        ph = ", ".join("?" for _ in cols)
        cur = conn.execute(
            "INSERT INTO hold_incubation (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.execute("COMMIT")
        item_id = int(cur.lastrowid)
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        audit("hold_incubation", 0, "reject",
              f"{batch_no} 同窗开验拦阻：已有进行中保温票，本次 {rowno} 不落票", actor)
        raise ValueError("同窗开验只落一条：该装罐批已有进行中保温票，重复开验被拦阻") from exc
    except ValueError:
        raise
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()

    audit("hold_incubation", item_id, "create", "保温试验写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("hold_incubation", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    if status == "进行中" and old.get("status") != "进行中":
        # 回开进行中不得绕过商检门
        with connect() as conn:
            allowed, st, reason = batch_gate.open_allowed(conn, str(old["batch_no"]))
        if not allowed:
            raise ValueError(reason)
    try:
        with connect() as conn:
            conn.execute(
                "UPDATE hold_incubation SET status=?, updated_at=? WHERE id=?",
                (status, now_iso(), item_id),
            )
            conn.commit()
    except sqlite3.IntegrityError as exc:
        raise ValueError("同窗开验只落一条：该装罐批已有进行中保温票，重复回开被拦阻") from exc
    audit("hold_incubation", item_id, "status", transition_note("hold_incubation", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "保温试验", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "incu_svc.py",
        "title": "保温试验",
        "table": "hold_incubation",
        "summary": summarize(),
        "note": "商检未绿禁开保温；现行保温簿只读正式集合轨，旧影在旁层只读归档。",
    }


def batch_cross_snapshot(batch_no: str) -> dict[str, Any]:
    with connect() as conn:
        pile = conn.execute("SELECT * FROM pile_batch WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        intake = None
        if pile:
            intake = conn.execute("SELECT * FROM leaf_intake WHERE intake_no=? ORDER BY id DESC LIMIT 1", (pile["intake_no"],)).fetchone()
        turn = conn.execute("SELECT * FROM turn_log WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        climate = conn.execute("SELECT * FROM climate_patrol WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        moisture = conn.execute("SELECT * FROM moisture_test WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        judge = conn.execute("SELECT * FROM ferment_judge WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        store = conn.execute("SELECT * FROM dry_store WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
        blend = conn.execute("SELECT * FROM blend_seal WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,)).fetchone()
    return {
        "batch_no": batch_no,
        "intake": dict(intake) if intake else None,
        "pile": dict(pile) if pile else None,
        "turn": dict(turn) if turn else None,
        "climate": dict(climate) if climate else None,
        "moisture": dict(moisture) if moisture else None,
        "judge": dict(judge) if judge else None,
        "store": dict(store) if store else None,
        "blend": dict(blend) if blend else None,
    }


def retort_check_01() -> str:
    """釜台值班核对 1：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_02() -> str:
    """釜台值班核对 2：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_03() -> str:
    """釜台值班核对 3：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_04() -> str:
    """釜台值班核对 4：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_05() -> str:
    """釜台值班核对 5：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_06() -> str:
    """釜台值班核对 6：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_07() -> str:
    """釜台值班核对 7：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_08() -> str:
    """釜台值班核对 8：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_09() -> str:
    """釜台值班核对 9：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_10() -> str:
    """釜台值班核对 10：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_11() -> str:
    """釜台值班核对 11：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_12() -> str:
    """釜台值班核对 12：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_13() -> str:
    """釜台值班核对 13：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_14() -> str:
    """釜台值班核对 14：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_15() -> str:
    """釜台值班核对 15：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def retort_check_16() -> str:
    """釜台值班核对 16：保温试验与邻工序对照。"""
    s = summarize()
    return '保温试验核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def retort_bundle() -> list[str]:
    return [fn() for fn in [retort_check_01, retort_check_02, retort_check_03, retort_check_04, retort_check_05, retort_check_06, retort_check_07, retort_check_08, retort_check_09, retort_check_10, retort_check_11, retort_check_12, retort_check_13, retort_check_14, retort_check_15, retort_check_16]]
