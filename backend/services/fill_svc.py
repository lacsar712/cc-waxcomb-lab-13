# -*- coding: utf-8 -*-
"""蜂巢脾蜜检台 · 灌装批（养蜂主链，非渥堆/色牢度/冷链同骨）。

waxcomb-13：已出库蜜罐（蜜仓出库链码已烙蜂群切流账册）禁回退待灌。
回退统一走 :func:`rollback_to_pending` 单轨写口：动写前择链码读引用，
命中已出库集合即拒；并发同窗由 BEGIN IMMEDIATE + 条件更新 + 回退簿保证
只产生一条 accepted 轨，正式表 fill_batch 零脏增。
"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso
from services import chain_book


def list_items(limit: int = 200, enrich: bool = True) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM fill_batch ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    items = [dict(r) for r in rows]
    if not enrich:
        return items
    cmap = chain_book.outbound_chain_map((r.get("fill_no") for r in items))
    return [
        chain_book.fill_read_model(r, cmap.get(str(r.get("fill_no"))))
        for r in items
    ]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM fill_batch WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def detail(item_id: int) -> dict[str, Any]:
    """灌装详情对读：正式行 + 链码引用 + 回退齐套灯（对出库旗而非待灌绿）。"""
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    chains = chain_book.outbound_chains_for(fill_no=item.get("fill_no"), fill_id=item_id)
    if not chains:
        chains = [chain_book.outbound_chain_map([item.get("fill_no")]).get(str(item.get("fill_no")))]
        chains = [c for c in chains if c]
    chain = chains[0] if chains else {}
    model = chain_book.fill_read_model(item, chain)
    lamp = chain_book.rollback_lamp(model, chains or None)
    return {"item": model, "chains": chains, "rollback": lamp}


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待灌')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("fill_no") in (None, ""):
        raise ValueError("fill_no不能为空")
    if data.get("shift_no") in (None, ""):
        raise ValueError("shift_no不能为空")
    if data.get("liters") in (None, ""):
        raise ValueError("liters不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["liters"] = float(data["liters"])

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['fill_no', 'shift_no', 'liters', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['fill_no', 'shift_no', 'liters', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO fill_batch (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("fill_batch", item_id, "create", "灌装批写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def rollback_to_pending(item_id: int, actor: str, reason: str = "") -> dict[str, Any]:
    """调度席「回待灌」唯一写口（单轨、并发安全、出库链码封闸）。

    - 已出库 / 链码在已出库集合：写 rejected 回退簿 + 审计，抛
      :class:`chain_book.RollbackBlocked`，行保持「已出库」；
    - 已是待灌：记 idempotent 轨，幂等返回（不重复变迁）；
    - 其余状态：BEGIN IMMEDIATE 锁内复校后条件更新为待灌，记一条 accepted。
    """
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    actor = actor or "system"

    conn = connect()
    conn.isolation_level = None  # 自行管理 BEGIN/COMMIT，避免隐式事务嵌套
    result_item: dict[str, Any] | None = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM fill_batch WHERE id=?", (item_id,)).fetchone()
        if not row:
            conn.execute("ROLLBACK")
            raise ValueError("记录不存在")
        current = dict(row)
        chains = chain_book.outbound_chains_for(
            fill_no=current.get("fill_no"), fill_id=item_id, conn=conn
        )
        block_reason = chain_book.block_reason_for(current, chains)
        chain_code = chains[0]["chain_code"] if chains else None
        fill_no = str(current.get("fill_no") or "")
        old_status = str(current.get("status") or "")

        if block_reason:
            chain_book.record_rollback_attempt(
                fill_id=item_id, fill_no=fill_no, from_status=old_status,
                to_status="待灌", verdict="rejected", actor=actor,
                reason=block_reason, chain_code=chain_code, conn=conn,
            )
            conn.execute("COMMIT")
            audit("fill_batch", item_id, "rollback_blocked", block_reason, actor)
            raise chain_book.RollbackBlocked(
                block_reason, chain_code=chain_code, fill_no=fill_no, status=old_status
            )

        if old_status == "待灌":
            chain_book.record_rollback_attempt(
                fill_id=item_id, fill_no=fill_no, from_status=old_status,
                to_status="待灌", verdict="idempotent", actor=actor,
                reason="已在待灌，重复回退按幂等单轨处理", chain_code=None, conn=conn,
            )
            conn.execute("COMMIT")
            result_item = get_item(item_id)
        else:
            cur = conn.execute(
                "UPDATE fill_batch SET status=?, updated_at=? WHERE id=?",
                ("待灌", now_iso(), item_id),
            )
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                raise RuntimeError("回退条件更新未命中任何行")
            chain_book.record_rollback_attempt(
                fill_id=item_id, fill_no=fill_no, from_status=old_status,
                to_status="待灌", verdict="accepted", actor=actor,
                reason=reason or f"调度回退 {old_status}→待灌（同窗单轨）",
                chain_code=None, conn=conn,
            )
            conn.execute("COMMIT")
    except chain_book.RollbackBlocked:
        raise
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()

    if result_item is None:
        audit(
            "fill_batch", item_id, "rollback_to_pending",
            f"fill_batch 从 {old.get('status')} 回退为 待灌；{reason or '单轨条件写'}",
            actor,
        )
        result_item = get_item(item_id)
    if not result_item:
        raise ValueError("写入后读取失败")
    return result_item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("fill_batch", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    if status == "待灌":
        # 任何「回待灌」写口（页面状态按钮/通用表单/API）都过单轨封闸。
        return rollback_to_pending(item_id, actor)
    with connect() as conn:
        conn.execute(
            "UPDATE fill_batch SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("fill_batch", item_id, "status", transition_note("fill_batch", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "灌装批", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "fill_svc.py",
        "title": "灌装批",
        "table": "fill_batch",
        "summary": summarize(),
        "note": "灌装批写口只服务本工序；已出库链码回退封闸见 chain_book；下游可读须走 hive_gate 联读。",
    }


def harvest_snapshot(shift_no: str) -> dict[str, Any]:
    with connect() as conn:
        shift = conn.execute("SELECT * FROM harvest_shift WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        hive = None
        if shift:
            hive = conn.execute("SELECT * FROM hive_registry WHERE hive_no=? ORDER BY id DESC LIMIT 1", (shift["hive_no"],)).fetchone()
        comb = conn.execute("SELECT * FROM comb_sample WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        extract = conn.execute("SELECT * FROM extract_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        moisture = conn.execute("SELECT * FROM moisture_refract WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        adul = conn.execute("SELECT * FROM adulteration_screen WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        fill = conn.execute("SELECT * FROM fill_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        label = None
        if fill:
            label = conn.execute("SELECT * FROM label_seal WHERE fill_no=? ORDER BY id DESC LIMIT 1", (fill["fill_no"],)).fetchone()
    return {
        "shift_no": shift_no,
        "hive": dict(hive) if hive else None,
        "shift": dict(shift) if shift else None,
        "comb": dict(comb) if comb else None,
        "extract": dict(extract) if extract else None,
        "moisture": dict(moisture) if moisture else None,
        "adulteration": dict(adul) if adul else None,
        "fill": dict(fill) if fill else None,
        "label": dict(label) if label else None,
    }


def wax_check_01() -> str:
    """蜂场值班核对 1：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_02() -> str:
    """蜂场值班核对 2：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_03() -> str:
    """蜂场值班核对 3：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_04() -> str:
    """蜂场值班核对 4：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_05() -> str:
    """蜂场值班核对 5：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_06() -> str:
    """蜂场值班核对 6：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_07() -> str:
    """蜂场值班核对 7：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_08() -> str:
    """蜂场值班核对 8：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_09() -> str:
    """蜂场值班核对 9：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_10() -> str:
    """蜂场值班核对 10：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_11() -> str:
    """蜂场值班核对 11：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_12() -> str:
    """蜂场值班核对 12：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_13() -> str:
    """蜂场值班核对 13：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_14() -> str:
    """蜂场值班核对 14：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_15() -> str:
    """蜂场值班核对 15：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_16() -> str:
    """蜂场值班核对 16：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def wax_bundle() -> list[str]:
    return [fn() for fn in [wax_check_01, wax_check_02, wax_check_03, wax_check_04, wax_check_05, wax_check_06, wax_check_07, wax_check_08, wax_check_09, wax_check_10, wax_check_11, wax_check_12, wax_check_13, wax_check_14, wax_check_15, wax_check_16]]
