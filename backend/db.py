# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("WAXCOMB_DATA") or "/data")
DB_PATH = DATA / "waxcomb.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hive_registry(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  hive_no TEXT NOT NULL, yard TEXT NOT NULL, frames REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS harvest_shift(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  shift_no TEXT NOT NULL, hive_no TEXT NOT NULL, target_baum REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS comb_sample(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sample_no TEXT NOT NULL, shift_no TEXT NOT NULL, cells_pct REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS extract_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  extract_no TEXT NOT NULL, shift_no TEXT NOT NULL, kg REAL NOT NULL, gap_hours REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS moisture_refract(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  refract_no TEXT NOT NULL, shift_no TEXT NOT NULL, brix REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS adulteration_screen(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  screen_no TEXT NOT NULL, shift_no TEXT NOT NULL, flag TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS fill_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fill_no TEXT NOT NULL, shift_no TEXT NOT NULL, liters REAL NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS label_seal(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label_no TEXT NOT NULL, fill_no TEXT NOT NULL, batch_code TEXT NOT NULL,
  status TEXT NOT NULL, note TEXT, actor TEXT, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
-- waxcomb-13 · 蜂群切流账册：蜜仓出库链码烙记（现行轨唯一，拒回刷）。
-- 已出库链码一经烙入即与灌装批/标签同轨固化；回退写口动写前必须择链码读引用。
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
);
-- waxcomb-13 · 回退簿：每次回退尝试一条轨（accepted/idempotent/rejected），
-- 正式表 fill_batch 永不因回退新增行；并发同窗由 BEGIN IMMEDIATE + 条件更新保证单轨。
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
);
CREATE INDEX IF NOT EXISTS idx_chain_ref
  ON chain_ledger(ref_table, ref_no, state);
CREATE UNIQUE INDEX IF NOT EXISTS uq_chain_active_out
  ON chain_ledger(ref_table, ref_no)
  WHERE state='已烙' AND chain_kind='蜜仓出库';
CREATE INDEX IF NOT EXISTS idx_rollback_fill
  ON rollback_log(fill_id, verdict);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    # timeout/busy_timeout：同窗并发回退时写锁等待而非立刻 database is locked。
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
