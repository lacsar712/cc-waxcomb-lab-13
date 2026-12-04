# -*- coding: utf-8 -*-
"""waxcomb-13 · 失败测乙（tests/test_wc_f13_out_b.py）。

复现：回退齐套灯（hive_gate → wax_rules readiness）把
「链码已出库」的 FL-勐海-01 涂成「可回待灌」绿；灌装列表/详情读模型
不拆出库旗；label_svc 侧贴码已封存标签仍可回改草稿，链码引用假绿。

救绿收口：
- 联读 readiness 新增「回退待灌闸」灯 code=rollback_pending：
  对已出库链码批 ok=False（红），detail 含出库与链码；
- hive_gate.snapshot 的 fill 带 outbound_chain_code / 出库旗，
  snap.chain.outbound 为已烙链码引用；
- fill_svc.list_items 与 detail 对读：列表认出库链码，详情对出库旗
  而非待灌绿；
- label_svc 列表带出链码引用；贴出库链码的已封存标签回改草稿必须拒，
  且标签仍「已封存」；
- 对照：普通已完成批的回退灯必须为绿（不得把所有回退都涂红）。
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from services import fill_svc, hive_gate, label_svc  # noqa: E402
from f13_support import CHAIN_CODE, FL_NO, LABEL_NO, SHIFT_NO, build_outbound_scenario  # noqa: E402

pytestmark = pytest.mark.usefixtures("f13_db")


def _lamp(readiness: dict, code: str = "rollback_pending") -> dict | None:
    for c in readiness.get("checks", []):
        if c.get("code") == code:
            return c
    return None


def test_b1_gate_rollback_lamp_must_be_red_for_outbound_chain(f13_db):
    build_outbound_scenario()
    snap = hive_gate.snapshot(SHIFT_NO)
    assert snap["shift"] is not None and snap["shift"]["shift_no"] == SHIFT_NO

    lamp = _lamp(snap["readiness"])
    assert lamp is not None, (
        "红档乙复现：readiness 齐套灯缺少「回退待灌闸」(code=rollback_pending)，"
        "出库链码状态没有任何回退红灯"
    )
    assert lamp["ok"] is False, (
        f"红档乙复现：出库链码被涂成可回待灌绿灯：{lamp!r}"
    )
    detail = str(lamp.get("detail") or "")
    assert "出库" in detail, f"红灯拒因须含「出库」：{detail!r}"
    assert CHAIN_CODE in detail or lamp.get("chain_code") == CHAIN_CODE, (
        f"红灯须择链码读引用并带出 {CHAIN_CODE}：{lamp!r}"
    )

    fill = snap.get("fill") or {}
    assert fill.get("status") == "已出库"
    assert fill.get("outbound_chain_code") == CHAIN_CODE, (
        f"详情/联读 fill 须对出库旗与链码，实际键={sorted(fill.keys())}"
    )
    chain = snap.get("chain") or {}
    outbound = chain.get("outbound") or []
    assert outbound and outbound[0].get("chain_code") == CHAIN_CODE, (
        f"snap.chain.outbound 须给出已出库集合引用：{chain!r}"
    )


def test_b2_fill_list_reads_outbound_chain_and_detail_reads_flag(f13_db):
    build_outbound_scenario()
    rows = fill_svc.list_items()
    row = next((r for r in rows if r.get("fill_no") == FL_NO), None)
    assert row is not None
    assert row.get("status") == "已出库"
    assert row.get("outbound") is True, "灌装列表须认出库旗 outbound=True"
    assert row.get("outbound_chain_code") == CHAIN_CODE, "灌装列表须读出库链码"
    assert row.get("rollback_blocked") is True, "列表行须带回退阻断旗"
    reason = str(row.get("rollback_reason") or "")
    assert "出库" in reason or "链码" in reason

    detail_fn = getattr(fill_svc, "detail", None)
    assert callable(detail_fn), "fill_svc 须提供 detail(item_id) 详情对读"
    detail = detail_fn(row["id"])
    assert detail["item"]["status"] == "已出库"
    lamp = detail.get("rollback") or {}
    assert lamp.get("ok") is False, f"详情回退灯不得为绿：{lamp!r}"
    assert detail.get("chains"), "详情须附链码引用列表"


def test_b3_label_svc_chain_sealed_label_not_fake_green(f13_db):
    build_outbound_scenario()
    labels = label_svc.list_items()
    lb = next((l for l in labels if l.get("label_no") == LABEL_NO), None)
    assert lb is not None
    assert lb.get("status") == "已封存"
    assert lb.get("outbound_chain_code") == CHAIN_CODE, (
        "标签列表须读出所贴蜜仓出库链码引用（label_svc 假绿）"
    )

    # 调度若在标签侧把已封存贴码标签回改草稿，链码引用会与账册对裂——必须拒
    with pytest.raises(Exception) as exc_info:
        label_svc.update_status(lb["id"], "草稿", "dispatcher")
    msg = str(exc_info.value)
    assert "出库" in msg or "链码" in msg or "封存" in msg, (
        f"标签回改拒因须点明链码/封存：{msg!r}"
    )
    assert label_svc.get_item(lb["id"])["status"] == "已封存", (
        "被拒后标签必须仍「已封存」"
    )


def test_b4_rollback_lamp_stays_green_for_ordinary_batch(f13_db):
    """对照边界：齐套灯只对出库链码涂红，普通已完成批回退灯为绿。"""
    fill_svc.create_item(
        {
            "fill_no": "FL-普通-灯04",
            "shift_no": "SH-普通-灯04",
            "liters": 8.0,
            "status": "已完成",
        },
        "dispatcher",
    )
    snap = hive_gate.snapshot("SH-普通-灯04")
    lamp = _lamp(snap["readiness"])
    assert lamp is not None
    assert lamp["ok"] is True, f"非出库批回退灯不应误红：{lamp!r}"
