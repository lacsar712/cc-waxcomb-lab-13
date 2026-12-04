# -*- coding: utf-8 -*-
"""班次联读闸：跨表只读拼装，不替代各工序写口。"""
from __future__ import annotations
from typing import Any

from db import connect
from services import chain_book
from services.wax_rules import readiness_from_snapshot


def snapshot(shift_no: str) -> dict[str, Any]:
    with connect() as conn:
        shift = conn.execute(
            "SELECT * FROM harvest_shift WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        hive = None
        if shift:
            hive = conn.execute(
                "SELECT * FROM hive_registry WHERE hive_no=? ORDER BY id DESC LIMIT 1",
                (shift["hive_no"],),
            ).fetchone()
        comb = conn.execute(
            "SELECT * FROM comb_sample WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        extract = conn.execute(
            "SELECT * FROM extract_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        moisture = conn.execute(
            "SELECT * FROM moisture_refract WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        adul = conn.execute(
            "SELECT * FROM adulteration_screen WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        fill = conn.execute(
            "SELECT * FROM fill_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
        ).fetchone()
        label = None
        if fill:
            label = conn.execute(
                "SELECT * FROM label_seal WHERE fill_no=? ORDER BY id DESC LIMIT 1",
                (fill["fill_no"],),
            ).fetchone()
        # waxcomb-13：回退前择链码读引用——从蜂群切流账册读已出库集合。
        outbound = []
        if fill:
            outbound = chain_book.outbound_chains_for(
                fill_no=fill["fill_no"], fill_id=fill["id"], conn=conn
            )

    fill_d = dict(fill) if fill else None
    if fill_d is not None:
        chain = outbound[0] if outbound else {}
        model = chain_book.fill_read_model(fill_d, chain)
        fill_d = model
    label_d = dict(label) if label else None
    if label_d is not None and outbound:
        label_d["outbound_chain_code"] = outbound[0].get("chain_code")

    snap = {
        "shift_no": shift_no,
        "hive": dict(hive) if hive else None,
        "shift": dict(shift) if shift else None,
        "comb": dict(comb) if comb else None,
        "extract": dict(extract) if extract else None,
        "moisture": dict(moisture) if moisture else None,
        "adulteration": dict(adul) if adul else None,
        "fill": fill_d,
        "label": label_d,
        "chain": {
            "outbound": outbound,
            "outbound_chain_code": outbound[0]["chain_code"] if outbound else None,
            "ledger": "chain_ledger",
        },
    }
    snap["readiness"] = readiness_from_snapshot(snap)
    return snap


def triage() -> dict[str, Any]:
    hints: list[dict[str, str]] = []
    chain_map = chain_book.outbound_chain_map()
    with connect() as conn:
        for row in conn.execute("SELECT * FROM hive_registry WHERE status='草稿'").fetchall():
            hints.append({"kind": "蜂群草稿", "ref": row["hive_no"], "text": "草稿蜂群禁开采蜜班次、禁开水分折射"})
        for row in conn.execute("SELECT * FROM hive_registry WHERE status='休蜂'").fetchall():
            hints.append({"kind": "休蜂", "ref": row["hive_no"], "text": "休蜂期禁抽巢脾、禁开班次"})
        for row in conn.execute("SELECT * FROM harvest_shift WHERE status='采蜜中'").fetchall():
            hints.append({"kind": "采蜜中", "ref": row["shift_no"], "text": "采蜜进行中禁改目标波美度"})
        for row in conn.execute("SELECT * FROM comb_sample WHERE status='未抽'").fetchall():
            hints.append({"kind": "未抽", "ref": row["shift_no"], "text": "巢脾未抽禁摇蜜落桶"})
        for row in conn.execute("SELECT * FROM moisture_refract WHERE status='未测'").fetchall():
            hints.append({"kind": "水分未测", "ref": row["shift_no"], "text": "水分未测禁掺假筛查"})
        for row in conn.execute("SELECT * FROM adulteration_screen WHERE status IN ('未清','可疑')").fetchall():
            hints.append({"kind": "掺假未清", "ref": row["shift_no"], "text": "掺假未清禁立灌装批"})
        for row in conn.execute("SELECT * FROM adulteration_screen WHERE status='退蜜'").fetchall():
            hints.append({"kind": "退蜜", "ref": row["shift_no"], "text": "退蜜判定禁封标签"})
        for row in conn.execute("SELECT * FROM fill_batch WHERE status='已出库'").fetchall():
            chain = chain_map.get(str(row["fill_no"]))
            code = chain["chain_code"] if chain else None
            code_tag = f"，链码 {code} 已烙账册拒回刷" if code else ""
            hints.append({
                "kind": "已出库",
                "ref": row["fill_no"],
                "text": f"已出库灌装禁回退待灌{code_tag}",
                **({"chain_code": code} if code else {}),
            })
        for row in conn.execute("SELECT * FROM label_seal WHERE status='草稿'").fetchall():
            hints.append({"kind": "草稿标签", "ref": row["label_no"], "text": "草稿标签不得冒充已封存"})
        for row in conn.execute("SELECT * FROM label_seal WHERE status='已封存'").fetchall():
            hints.append({"kind": "已封存", "ref": row["label_no"], "text": "已封存禁回改草稿标签"})
    return {"count": len(hints), "items": hints[:80]}


def board() -> dict[str, Any]:
    with connect() as conn:
        shifts = conn.execute("SELECT shift_no, status FROM harvest_shift ORDER BY id").fetchall()
    cards = []
    for s in shifts:
        snap = snapshot(s["shift_no"])
        cards.append({
            "shift_no": s["shift_no"],
            "status": s["status"],
            "blocked_count": snap["readiness"]["blocked_count"],
            "summary_zh": snap["readiness"]["summary_zh"],
        })
    return {"count": len(cards), "items": cards}
