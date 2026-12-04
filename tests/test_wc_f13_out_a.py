# -*- coding: utf-8 -*-
"""waxcomb-13 · 失败测甲（tests/test_wc_f13_out_a.py）。

复现：FL-勐海-01 已贴蜜仓出库链码、状态「已出库」，调度点「回退待灌」。
红档（修复前）现象：fill_svc 写口不拦，UPDATE 把已出库写成待灌，
待灌行计数上涨；回退正式行出现脏变/脏增。

救绿收口：
- 回退写口必须拒（RollbackBlocked / ValueError，拒因点明出库链码）；
- 行仍「已出库」；待灌计数不增、fill_batch 总行不增、同 fill_no 仍一行；
- 不留下 accepted 回退轨；
- 只堵已出库：普通「已完成」批仍允许单轨回退待灌（防过度封堵）。
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from db import connect  # noqa: E402
from services import fill_svc  # noqa: E402
from f13_support import (  # noqa: E402
    CHAIN_CODE,
    FL_NO,
    build_outbound_scenario,
    fill_counts,
)

pytestmark = pytest.mark.usefixtures("f13_db")


def _attempt_status_rollback(fill_id: int, actor: str = "dispatcher"):
    """模拟调度席在灌装批页点「回待灌」：走既有状态写口。"""
    return fill_svc.update_status(fill_id, "待灌", actor)


def test_a1_outbound_rollback_write_must_reject_with_reason(f13_db):
    sc = build_outbound_scenario()
    with pytest.raises(Exception) as exc_info:
        _attempt_status_rollback(sc["fill_id"])
    err = exc_info.value
    msg = str(err)
    assert ("出库" in msg or "链码" in msg), f"拒因必须点明已出库/链码，实际：{msg!r}"
    code = getattr(err, "code", "") or ""
    assert code == "OUTBOUND_ROLLBACK_BLOCKED" or "禁回退" in msg, (
        f"拒因须带稳定码 OUTBOUND_ROLLBACK_BLOCKED 或「禁回退」语义，实际 code={code!r} msg={msg!r}"
    )
    assert getattr(err, "chain_code", None) in (CHAIN_CODE, None) or CHAIN_CODE in msg


def test_a2_row_stays_outbound_and_pending_count_does_not_grow(f13_db):
    sc = build_outbound_scenario()
    before = fill_counts(FL_NO)

    blocked = None
    try:
        _attempt_status_rollback(sc["fill_id"])
    except Exception as exc:  # 修复后期望进入此分支
        blocked = exc

    assert blocked is not None, (
        "红档甲复现：已出库 FL-勐海-01 回退待灌被写口直接放行（假绿），"
        "未抛任何拒因"
    )

    item = fill_svc.get_item(sc["fill_id"])
    assert item is not None
    assert item["status"] == "已出库", f"回退后状态被对裂成 {item['status']!r}"

    after = fill_counts(FL_NO)
    assert after["pending"] == before["pending"], (
        f"待灌行计数上涨：before={before['pending']} after={after['pending']}"
    )
    assert after["total"] == before["total"], "灌装正式表总行数不得脏增/脏减"
    assert after["same_fill_no_rows"] == 1, "同一 FL-勐海-01 不得双写第二行"
    assert after["accepted_tracks"] == 0, "已出库批不得留下 accepted 回退轨"
    assert after["active_outbound_chains"] == 1, "出库链码账册印记得保持唯一"


def test_a3_dedicated_single_track_rollback_entry_is_guarded(f13_db):
    sc = build_outbound_scenario()
    rollback = getattr(fill_svc, "rollback_to_pending", None)
    assert callable(rollback), "fill_svc 须提供 rollback_to_pending 单轨回退写口"
    with pytest.raises(Exception) as exc_info:
        rollback(sc["fill_id"], "dispatcher", reason="调度同窗误点")
    assert "出库" in str(exc_info.value) or "链码" in str(exc_info.value)
    assert fill_svc.get_item(sc["fill_id"])["status"] == "已出库"
    assert fill_counts(FL_NO)["accepted_tracks"] == 0


def test_a4_only_outbound_is_blocked_normal_batch_can_rollback(f13_db):
    """收口边界：只堵已出库蜜罐；普通已完成批回退待灌必须可用且单轨。"""
    item = fill_svc.create_item(
        {
            "fill_no": "FL-普通-02",
            "shift_no": "SH-普通-02",
            "liters": 12.5,
            "status": "已完成",
            "note": "非出库对照",
        },
        "dispatcher",
    )
    rollback = getattr(fill_svc, "rollback_to_pending", None)
    assert callable(rollback)
    out = rollback(item["id"], "dispatcher")
    assert out["status"] == "待灌"
    with connect() as conn:
        rows = conn.execute(
            "SELECT COUNT(*) c FROM fill_batch WHERE fill_no='FL-普通-02'"
        ).fetchone()["c"]
        accepted = conn.execute(
            "SELECT COUNT(*) c FROM rollback_log WHERE fill_no='FL-普通-02' "
            "AND verdict='accepted'"
        ).fetchone()["c"]
    assert rows == 1, "合法回退也不得新增正式行"
    assert accepted == 1, "合法回退只应有一条 accepted 轨"
