# -*- coding: utf-8 -*-
"""waxcomb-13 · 争用失败测丙（tests/test_wc_f13_out_c.py）。

复现：两名调度同窗对同一蜜罐 FL-勐海-01 同时点「回待灌」，
修复前两条写口都成功（双成功），待灌态被双写。

救绿收口：
- 同一出库蜜罐两端并发回退：0 成功、2 拒因；行仍已出库；
- 待灌计数不增、同 fill_no 仍一行、accepted 回退轨为 0（同窗单轨）；
- 对照：同一普通蜜罐两端并发合法回退，恰一条 accepted 轨、最终待灌、
  正式行零脏增（条件更新 + BEGIN IMMEDIATE 串行化 + 幂等单轨）。
"""
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from db import connect  # noqa: E402
from services import fill_svc  # noqa: E402
from f13_support import FL_NO, build_outbound_scenario, fill_counts  # noqa: E402

pytestmark = pytest.mark.usefixtures("f13_db")


def run_concurrent(fn, n: int = 2):
    """Barrier 对齐后 n 线程同刻调用，返回 [(outcome, payload), ...]。"""
    barrier = threading.Barrier(n)
    results: list[tuple[str, object]] = []
    lock = threading.Lock()

    def worker():
        barrier.wait(timeout=30)
        try:
            value = fn()
            outcome = ("ok", value)
        except Exception as exc:  # noqa: BLE001
            outcome = ("err", f"{type(exc).__name__}: {exc}")
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, name=f"f13-race-{i}") for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
        assert not t.is_alive(), "并发工作线程超时"
    return results


def test_c1_two_dispatchers_concurrent_rollback_outbound_both_blocked(f13_db):
    sc = build_outbound_scenario()

    results = run_concurrent(
        lambda: fill_svc.update_status(sc["fill_id"], "待灌", "dispatcher"), n=2
    )
    assert len(results) == 2
    oks = [r for r in results if r[0] == "ok"]
    errs = [r for r in results if r[0] == "err"]

    assert len(oks) == 0, (
        f"争用红档复现：同一已出库蜜罐两路并发回退竟有 {len(oks)} 路成功：{results!r}"
    )
    assert len(errs) == 2, f"两路都应得到拒因，实际：{results!r}"
    for _, payload in errs:
        assert "出库" in str(payload) or "链码" in str(payload), (
            f"并发拒因须带出库链码语义：{payload!r}"
        )

    item = fill_svc.get_item(sc["fill_id"])
    assert item["status"] == "已出库"
    counts = fill_counts(FL_NO)
    assert counts["pending"] == 0, counts
    assert counts["same_fill_no_rows"] == 1, counts
    assert counts["total"] == 1, counts
    assert counts["accepted_tracks"] == 0, counts
    assert counts["active_outbound_chains"] == 1, counts


def test_c2_concurrent_rollback_ordinary_tank_single_track(f13_db):
    item = fill_svc.create_item(
        {
            "fill_no": "FL-争用-03",
            "shift_no": "SH-争用-03",
            "liters": 20.0,
            "status": "已完成",
        },
        "dispatcher",
    )
    rollback = getattr(fill_svc, "rollback_to_pending", None)
    assert callable(rollback)

    results = run_concurrent(
        lambda: rollback(item["id"], "dispatcher", reason="同窗双调度"), n=2
    )
    # 单轨语义：两路调用都可返回（第二路幂等），但状态变迁只发生一次
    assert all(r[0] == "ok" for r in results), f"合法回退并发不应报错：{results!r}"

    final = fill_svc.get_item(item["id"])
    assert final["status"] == "待灌"
    with connect() as conn:
        fill_rows = conn.execute(
            "SELECT COUNT(*) c FROM fill_batch WHERE fill_no='FL-争用-03'"
        ).fetchone()["c"]
        accepted = conn.execute(
            "SELECT COUNT(*) c FROM rollback_log WHERE fill_no='FL-争用-03' "
            "AND verdict='accepted'"
        ).fetchone()["c"]
        idempotent = conn.execute(
            "SELECT COUNT(*) c FROM rollback_log WHERE fill_no='FL-争用-03' "
            "AND verdict='idempotent'"
        ).fetchone()["c"]
        pending = conn.execute(
            "SELECT COUNT(*) c FROM fill_batch WHERE status='待灌'"
        ).fetchone()["c"]
    assert fill_rows == 1, "并发回退不得双写正式行"
    assert accepted == 1, f"同窗回退必须单轨：accepted={accepted} idempotent={idempotent}"
    assert idempotent in (0, 1), "第二路最多记一条幂等轨"
    assert pending == 1
