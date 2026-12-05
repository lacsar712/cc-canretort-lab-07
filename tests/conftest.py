# -*- coding: utf-8 -*-
"""Shared test bootstrap: isolated data dir + per-test clean slate."""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

_TMP = tempfile.mkdtemp(prefix="canretort-f07-")
os.environ["CANRETORT_DATA"] = _TMP
atexit.register(lambda: shutil.rmtree(_TMP, ignore_errors=True))

DATA_TABLES = (
    "can_batch", "vent_seal", "retort_curve", "f0_total", "cool_depress",
    "qc_inspection", "hold_incubation", "hold_incubation_shadow", "hold_incu_lock",
    "out_cert", "audit_log", "users",
)


@pytest.fixture(autouse=True)
def _clean_db():
    from db import connect, ensure_db

    ensure_db()
    with connect() as conn:
        for t in DATA_TABLES:
            conn.execute(f"DELETE FROM {t}")
        conn.commit()
    yield
