# -*- coding: utf-8 -*-
"""失败测丙：承接轨绑定、影子双写两轨、旧影只读归档、新簿改读新集、开验笺指纹。"""
from __future__ import annotations

import pytest

import f07_fixture as fx
from db import connect
from services import incu_svc, insp_svc, batch_gate


def test_c_open_requires_selected_rail():
    fx.prepare(insp_status="已过")
    payload = fx.make_payload(rail=None)
    with pytest.raises(ValueError) as ei:
        incu_svc.create_item(payload, "试验员甲")
    assert "承接轨" in str(ei.value)


def test_c_unknown_rail_rejected():
    fx.prepare(insp_status="已过")
    with pytest.raises(ValueError):
        incu_svc.create_item({**fx.make_payload(), "rail": "野轨"}, "试验员甲")


def test_c_legacy_rail_locked_rejected():
    """商检合格切流锁烙进杀菌釜物化包：切流后旧轨只读，需换到正式集合轨。"""
    fx.prepare(insp_status="已过")
    with pytest.raises(ValueError) as ei:
        incu_svc.create_item({**fx.make_payload(), "rail": "legacy"}, "试验员甲")


def test_c_shadow_double_write_both_rails():
    fx.prepare(insp_status="未过")
    fx.insert_incu_direct()
    shadow = incu_svc.shadow_ledger(fx.BATCH)
    assert shadow["legacy"]["status"] in ("进行中", "失败", "已通过")
    assert shadow["legacy"]["archived"] is True
    assert shadow["legacy"]["readonly"] is True
    assert shadow["current"]["batch_no"] == fx.BATCH
    assert shadow["current"]["open_allowed"] is False
    assert shadow["dual_track"] is True


def test_c_shadow_audit_double_write():
    fx.prepare(insp_status="未过")
    fx.insert_incu_direct()
    incu_svc.archive_legacy(fx.BATCH, "审计员")
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log WHERE table_name='hold_incubation_shadow' AND detail LIKE ?",
            (f"%{fx.BATCH}%",),
        ).fetchall()
    assert len(rows) >= 1


def test_c_current_ledger_reads_new_set_only():
    fx.prepare(insp_status="未过")
    fx.insert_incu_direct()
    incu_svc.archive_legacy(fx.BATCH, "审计员")
    assert fx.count_rows("hold_incubation", fx.BATCH) == 0, "旧影须移出正式保温簿"
    assert fx.count_rows("hold_incubation_shadow", fx.BATCH) == 1, "旧影只读归档封存"
    # 现行保温簿改读新集：已过才可开验
    with pytest.raises(ValueError):
        incu_svc.create_item(fx.make_payload(), "试验员甲")


def test_c_open_slip_binds_side_layer_fingerprint():
    fx.prepare(insp_status="未过")
    with pytest.raises(ValueError) as ei:
        incu_svc.create_item(fx.make_payload(), "试验员甲")
    msg = str(ei.value)
    assert "指纹" in msg


def test_c_gate_triage_dedup_by_batch():
    fx.prepare(insp_status="未过")
    triage = batch_gate.triage()
    hits = [h for h in triage["items"] if h["ref"] == fx.BATCH and h["kind"] == "商检未过"]
    assert len(hits) == 1


def test_c_gate_snapshot_does_not_read_shadow():
    fx.prepare(insp_status="未过")
    fx.insert_incu_direct()
    incu_svc.archive_legacy(fx.BATCH, "审计员")
    snap = batch_gate.snapshot(fx.BATCH)
    assert snap["incu"] is None, "联读只挂被选轨，不得读旧影"
    assert snap["insp"]["status"] == "未过"


def test_c_snapshot_ignores_unbound_rail_row():
    """未绑正式集合轨的行（旧影候选）不得被联读当成保温进度。"""
    fx.prepare(insp_status="已过")
    fx.insert_incu_direct(status="已通过")
    snap = batch_gate.snapshot(fx.BATCH)
    assert snap["incu"] is None
    incu_check = [c for c in snap["readiness"]["checks"] if c["code"] == "incu_pass"][0]
    assert incu_check["ok"] is False


def test_c_reopen_in_progress_blocked_without_double_ticket():
    """已有进行中票时把另一条回开进行中，须被唯一索引拦成 ValueError，不得双开。"""
    fx.prepare(insp_status="已过")
    incu_svc.create_item(fx.make_payload(incu_no="HB-一号"), "甲")
    fx.insert_incu_row_status_only("HB-二号", status="失败")
    row = [r for r in fx.list_all_rows() if r["incu_no"] == "HB-二号"][0]
    with pytest.raises(ValueError) as ei:
        incu_svc.update_status(row["id"], "进行中", "乙")
    assert "同窗开验只落一条" in str(ei.value)
    assert fx.count_in_progress(fx.BATCH) == 1


def test_c_selected_rail_only_is_read():
    fx.prepare(insp_status="未过")
    fx.insert_incu_direct()
    incu_svc.archive_legacy(fx.BATCH, "审计员")
    heads = incu_svc.list_items()
    assert heads == [], "现行保温簿不读被拒/旧影行"


def test_c_passed_inspection_opens_on_selected_rail():
    fx.prepare(insp_status="已过")
    item = incu_svc.create_item({**fx.make_payload(), "rail": "formal"}, "试验员甲")
    assert item["status"] == "进行中"
    assert item.get("rail") in ("formal", None)
