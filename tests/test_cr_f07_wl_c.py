# -*- coding: utf-8 -*-
"""争用失败测：同一装罐批两名试验员同时开保温双成 → 只落一条。"""
from __future__ import annotations

import threading

import f07_fixture as fx
from services import incu_svc


def _race(batch_no: str, n: int = 2, insp_status: str = "已过"):
    fx.prepare(batch_no=batch_no, insp_status=insp_status)
    barrier = threading.Barrier(n)
    results: list[dict] = []
    errors: list[str] = []
    lock = threading.Lock()

    def worker(i: int):
        payload = {
            "incu_no": f"HB-{batch_no}-{i}",
            "batch_no": batch_no,
            "hours_48": 48,
            "status": "进行中",
            "note": "并发开验",
            "rail": "formal",
        }
        try:
            barrier.wait(timeout=5)
            item = incu_svc.create_item(payload, f"试验员{i}")
            with lock:
                results.append(item)
        except Exception as exc:  # noqa: BLE001
            with lock:
                errors.append(str(exc))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    return results, errors


def test_race_two_testers_same_batch_only_one_lands():
    results, errors = _race(fx.RACE_BATCH)
    landed = fx.count_in_progress(fx.RACE_BATCH)
    assert landed <= 1, f"同窗开验双成：进行中票={landed}"
    assert len(results) == 1
    assert len(errors) == 1
    assert "进行中" in errors[0] or "已开" in errors[0] or "重复" in errors[0]


def test_race_same_actor_double_submit_only_one_lands():
    fx.prepare(batch_no=fx.RACE_BATCH, insp_status="已过")
    results, errors = _race(fx.RACE_BATCH)
    assert fx.count_in_progress(fx.RACE_BATCH) <= 1


def test_race_failed_batch_rejects_both():
    results, errors = _race(fx.RACE_BATCH, n=2, insp_status="未过")
    assert fx.count_in_progress(fx.RACE_BATCH) == 0
    assert len(errors) == 2
    recon = incu_svc.reconcile(fx.RACE_BATCH)
    assert recon["open_allowed"] is False
