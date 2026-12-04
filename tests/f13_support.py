# -*- coding: utf-8 -*-
"""waxcomb-13 · f13 红档共用夹具。

场景主线（题面 FL-勐海-01）：
  HV-勐海-01 正式蜂群 → SH-勐海-01 已收工 → CB-勐海-01 已抽
  → EX-勐海-01 已落桶 → MR-勐海-01 已测 → AD-勐海-01 已清
  → FL-勐海-01 已出库（贴蜜仓出库链码 CC-OUT-MH-01）
  → LB-勐海-01 已封存（批次码即出库链码）。

红档阶段 db.SCHEMA 尚无链码账册/回退簿，本模块先按最终表结构建表，
实现落地后 db.SCHEMA 含同构表，CREATE IF NOT EXISTS 为幂等空转。
"""
from __future__ import annotations

from typing import Any

from db import connect, now_iso

FL_NO = "FL-勐海-01"
SHIFT_NO = "SH-勐海-01"
HIVE_NO = "HV-勐海-01"
COMB_NO = "CB-勐海-01"
EXTRACT_NO = "EX-勐海-01"
MOISTURE_NO = "MR-勐海-01"
ADUL_NO = "AD-勐海-01"
LABEL_NO = "LB-勐海-01"
CHAIN_CODE = "CC-OUT-MH-01"

CHAIN_LEDGER_DDL = """
CREATE TABLE IF NOT EXISTS chain_ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  chain_code TEXT NOT NULL UNIQUE,
  chain_kind TEXT NOT NULL,
  ref_table TEXT NOT NULL DEFAULT 'fill_batch',
  ref_no TEXT NOT NULL,
  fill_id INTEGER,
  label_no TEXT,
  track TEXT NOT NULL DEFAULT 'outbound',
  state TEXT NOT NULL DEFAULT '已烙',
  imprinted_by TEXT,
  note TEXT,
  created_at TEXT,
  updated_at TEXT
)
"""

ROLLBACK_LOG_DDL = """
CREATE TABLE IF NOT EXISTS rollback_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fill_id INTEGER NOT NULL,
  fill_no TEXT NOT NULL,
  from_status TEXT,
  to_status TEXT NOT NULL,
  chain_code TEXT,
  verdict TEXT NOT NULL,
  reason TEXT,
  actor TEXT,
  created_at TEXT
)
"""

CHAIN_INDEX_DDL = (
    "CREATE INDEX IF NOT EXISTS idx_chain_ref "
    "ON chain_ledger(ref_table, ref_no, state)"
)
CHAIN_ACTIVE_UNIQUE_DDL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_chain_active_out "
    "ON chain_ledger(ref_table, ref_no) "
    "WHERE state='已烙' AND chain_kind='蜜仓出库'"
)
ROLLBACK_INDEX_DDL = (
    "CREATE INDEX IF NOT EXISTS idx_rollback_fill "
    "ON rollback_log(fill_id, verdict)"
)


def ensure_f13_tables(conn) -> None:
    statements = [
        CHAIN_LEDGER_DDL,
        ROLLBACK_LOG_DDL,
        CHAIN_INDEX_DDL,
        CHAIN_ACTIVE_UNIQUE_DDL,
        ROLLBACK_INDEX_DDL,
    ]
    conn.executescript(";\n".join(s.strip().rstrip(";") for s in statements) + ";\n")
    conn.commit()


def build_outbound_scenario(
    *,
    chain_code: str = CHAIN_CODE,
    fill_no: str = FL_NO,
    shift_no: str = SHIFT_NO,
    hive_no: str = HIVE_NO,
    label_no: str = LABEL_NO,
    fill_status: str = "已出库",
    imprint: bool = True,
    actor: str = "f13-fixture",
) -> dict[str, Any]:
    """写入 FL-勐海-01 全链场景，返回关键 id/码。"""
    ts = now_iso()
    with connect() as conn:
        ensure_f13_tables(conn)
        conn.execute(
            "INSERT INTO hive_registry(hive_no, yard, frames, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (hive_no, "勐海茶区", 30.0, "正式", "FL-勐海-01 出库链码主群", actor, ts, ts),
        )
        conn.execute(
            "INSERT INTO harvest_shift(shift_no, hive_no, target_baum, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (shift_no, hive_no, 42.5, "已收工", "f13 巡页班次", actor, ts, ts),
        )
        conn.execute(
            "INSERT INTO comb_sample(sample_no, shift_no, cells_pct, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (COMB_NO, shift_no, 88.0, "已抽", "f13 巢脾抽检", actor, ts, ts),
        )
        conn.execute(
            "INSERT INTO extract_batch(extract_no, shift_no, kg, gap_hours, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (EXTRACT_NO, shift_no, 612.0, 96.0, "已落桶", "f13 摇蜜落桶", actor, ts, ts),
        )
        conn.execute(
            "INSERT INTO moisture_refract(refract_no, shift_no, brix, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (MOISTURE_NO, shift_no, 18.6, "已测", "f13 水分折射", actor, ts, ts),
        )
        conn.execute(
            "INSERT INTO adulteration_screen(screen_no, shift_no, flag, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (ADUL_NO, shift_no, "无异常", "已清", "f13 掺假筛查", actor, ts, ts),
        )
        cur = conn.execute(
            "INSERT INTO fill_batch(fill_no, shift_no, liters, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (fill_no, shift_no, 600.0, fill_status,
             "已贴蜜仓出库链码 " + chain_code, actor, ts, ts),
        )
        fill_id = int(cur.lastrowid)
        cur_lb = conn.execute(
            "INSERT INTO label_seal(label_no, fill_no, batch_code, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (label_no, fill_no, chain_code, "已封存",
             "蜜仓出库链码贴码封存", actor, ts, ts),
        )
        label_id = int(cur_lb.lastrowid)
        if imprint:
            conn.execute(
                "INSERT INTO chain_ledger(chain_code, chain_kind, ref_table, ref_no, fill_id, label_no, "
                "track, state, imprinted_by, note, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (chain_code, "蜜仓出库", "fill_batch", fill_no, fill_id, label_no,
                 "outbound", "已烙", actor,
                 f"{fill_no} 蜜仓出库链码烙入蜂群切流账册，拒回刷", ts, ts),
            )
        conn.commit()
    return {
        "fill_id": fill_id,
        "label_id": label_id,
        "fill_no": fill_no,
        "shift_no": shift_no,
        "label_no": label_no,
        "chain_code": chain_code,
    }


def fill_counts(fill_no: str = FL_NO) -> dict[str, int]:
    with connect() as conn:
        pending = conn.execute(
            "SELECT COUNT(*) c FROM fill_batch WHERE status='待灌'"
        ).fetchone()["c"]
        total = conn.execute("SELECT COUNT(*) c FROM fill_batch").fetchone()["c"]
        same_no = conn.execute(
            "SELECT COUNT(*) c FROM fill_batch WHERE fill_no=?", (fill_no,)
        ).fetchone()["c"]
        accepted = 0
        rejected = 0
        try:
            accepted = conn.execute(
                "SELECT COUNT(*) c FROM rollback_log WHERE fill_no=? AND verdict='accepted'",
                (fill_no,),
            ).fetchone()["c"]
            rejected = conn.execute(
                "SELECT COUNT(*) c FROM rollback_log WHERE fill_no=? AND verdict='rejected'",
                (fill_no,),
            ).fetchone()["c"]
        except Exception:
            pass
        out_chains = 0
        try:
            out_chains = conn.execute(
                "SELECT COUNT(*) c FROM chain_ledger WHERE ref_no=? AND state='已烙' "
                "AND chain_kind='蜜仓出库'",
                (fill_no,),
            ).fetchone()["c"]
        except Exception:
            pass
    return {
        "pending": int(pending),
        "total": int(total),
        "same_fill_no_rows": int(same_no),
        "accepted_tracks": int(accepted),
        "rejected_tracks": int(rejected),
        "active_outbound_chains": int(out_chains),
    }
