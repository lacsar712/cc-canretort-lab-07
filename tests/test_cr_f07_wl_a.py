# -*- coding: utf-8 -*-
"""失败测甲：商检未过仍开出保温验，进行中票变多。"""
from __future__ import annotations

import pytest

import f07_fixture as fx
from services import incu_svc, insp_svc


def test_a_unpassed_inspection_rejects_incubation_open():
    fx.prepare(insp_status="未过")
    before = fx.count_in_progress(fx.BATCH)
    with pytest.raises(ValueError) as ei:
        incu_svc.create_item(fx.make_payload(), "试验员甲")
    assert "商检未过" in str(ei.value)
    assert fx.count_in_progress(fx.BATCH) == before, "拒因必须不落进行中票"
    assert fx.count_rows("hold_incubation", fx.BATCH) == 0


def test_a_pending_inspection_rejects_incubation_open():
    fx.prepare(insp_status="待抽")
    before = fx.count_in_progress(fx.BATCH)
    with pytest.raises(ValueError):
        incu_svc.create_item(fx.make_payload(), "试验员甲")
    assert fx.count_in_progress(fx.BATCH) == before


def test_a_no_inspection_row_rejects_incubation_open():
    fx.prepare(insp_status=None)
    with pytest.raises(ValueError) as ei:
        incu_svc.create_item(fx.make_payload(), "试验员甲")
    assert "商检" in str(ei.value)
    assert fx.count_rows("hold_incubation", fx.BATCH) == 0


def test_a_passed_inspection_allows_incubation_open():
    fx.prepare(insp_status="已过")
    item = incu_svc.create_item(fx.make_payload(), "试验员甲")
    assert item["status"] == "进行中"


# ---- 失败测乙：保温对账屏不得把商检红灯刷成可开验绿 ----

def test_b_recon_screen_shows_red_and_rejection_reason():
    fx.prepare(insp_status="未过")
    recon = incu_svc.reconcile(fx.BATCH)
    assert recon["insp_status"] == "未过"
    assert recon["insp_green"] is False
    assert recon["open_allowed"] is False
    assert recon["blocked_reason"] and "商检未过" in recon["blocked_reason"]


def test_b_recon_screen_read_only_judgement_view():
    """商检详情只读判定档：不能在该视图改商检结论，绿灯也不得伪造。"""
    fx.prepare(insp_status="未过")
    view = insp_svc.judgement_view(fx.BATCH)
    assert view["insp_status"] == "未过"
    assert view["judgement"] == "未过"
    assert view["readonly"] is True
    assert view["readonly_fields"] == ["status"]
    # 未过不得因为开验请求而翻绿
    assert view["open_incu_allowed"] is False


def test_b_recon_list_rejects_open_and_keeps_reason():
    fx.prepare(insp_status="未过")
    listing = incu_svc.list_items()
    summary = incu_svc.summarize()
    assert summary["by_status"].get("进行中", 0) == 0
    assert listing == []
    # 商检详情与保温列表同屏核：拒因留在保温详情
    insp_items = insp_svc.list_items()
    assert [i for i in insp_items if i["batch_no"] == fx.BATCH and i["status"] == "未过"]
    # 拒因是保温侧新增字段（不改商检结论）
    detail = incu_svc.reconcile(fx.BATCH)
    assert detail["open_allowed"] is False


def test_b_recon_does_not_green_after_attempt():
    fx.prepare(insp_status="未过")
    try:
        incu_svc.create_item(fx.make_payload(), "试验员甲")
    except ValueError:
        pass
    recon = incu_svc.reconcile(fx.BATCH)
    assert recon["insp_green"] is False
    assert recon["open_allowed"] is False
    assert recon["insp_status"] == "未过"
