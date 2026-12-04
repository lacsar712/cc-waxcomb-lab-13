# -*- coding: utf-8 -*-
"""waxcomb-13 · f13 红档共用 pytest 配置。

每个用例拿到独立临时库（monkeypatch 到 db 模块全局，服务层
`from db import connect` 的函数其 __globals__ 即 db 模块，故全部写口
都会落到临时库），互不污染，也不碰 /data 与既有 .testdata*。
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture()
def f13_db(tmp_path, monkeypatch):
    import db

    data_dir = tmp_path / "waxcomb_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(db, "DATA", data_dir)
    monkeypatch.setattr(db, "DB_PATH", data_dir / "waxcomb.sqlite3")
    db.ensure_db()
    try:
        from auth import ensure_users

        ensure_users()
    except Exception:
        pass
    return data_dir
