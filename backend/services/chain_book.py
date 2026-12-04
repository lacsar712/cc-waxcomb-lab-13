# -*- coding: utf-8 -*-
"""waxcomb-13 · 蜂群切流账册 / 蜜仓出库链码闸（fill_svc、label_svc、hive_gate 共用）。

口径（FL-勐海-01）：
- 蜜仓出库链码一经烙入 ``chain_ledger``（kind=蜜仓出库, state=已烙），
  即与灌装批、已封存标签同轨固化，**拒回刷**；
- 已出库蜜罐**禁回退待灌**：回退写口动写前先择链码、读引用，命中
  「已出库集合」即抛 :class:`RollbackBlocked`；
- 不做影子旁轨双写；旧轨仅可归档只读（state=已归档），现行轨唯一
  （部分唯一索引 uq_chain_active_out 兜底）；
- 本模块只读账册 + 烙记/回退簿记录，不替代各工序写口。
"""
from __future__ import annotations

from typing import Any, Iterable

from db import audit, connect, now_iso

OUTBOUND_KIND = "蜜仓出库"
STATE_IMPRINTED = "已烙"
STATE_ARCHIVED = "已归档"
TRACK_OUTBOUND = "outbound"
TRACK_ARCHIVE = "archive"

BLOCK_CODE = "OUTBOUND_ROLLBACK_BLOCKED"


class RollbackBlocked(ValueError):
    """已出库链码封死回退待灌。HTTP 层按 400 返回结构化拒因。"""

    def __init__(
        self,
        reason: str,
        *,
        code: str = BLOCK_CODE,
        chain_code: str | None = None,
        fill_no: str | None = None,
        status: str | None = None,
    ) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.chain_code = chain_code
        self.fill_no = fill_no
        self.status = status


# ---------------------------------------------------------------------------
# 链码账册（蜂群切流账册）
# ---------------------------------------------------------------------------

def _row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def imprint_outbound_chain(
    chain_code: str,
    *,
    fill_no: str,
    fill_id: int | None = None,
    label_no: str | None = None,
    actor: str = "system",
    note: str | None = None,
    conn=None,
) -> dict[str, Any]:
    """把蜜仓出库链码烙入账册（幂等：同链码重复烙记返回既有行）。"""
    ts = now_iso()
    own = conn is None
    if own:
        conn = connect()
    try:
        existing = conn.execute(
            "SELECT * FROM chain_ledger WHERE chain_code=?", (chain_code,)
        ).fetchone()
        if existing:
            row = _row_to_dict(existing)
            if own:
                conn.commit()
            return row
        conn.execute(
            "INSERT INTO chain_ledger(chain_code, chain_kind, ref_table, ref_no, fill_id, "
            "label_no, track, state, imprinted_by, note, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                chain_code, OUTBOUND_KIND, "fill_batch", fill_no, fill_id, label_no,
                TRACK_OUTBOUND, STATE_IMPRINTED, actor,
                note or f"{fill_no} 蜜仓出库链码烙入蜂群切流账册，拒回刷", ts, ts,
            ),
        )
        if own:
            conn.commit()
        row = conn.execute("SELECT * FROM chain_ledger WHERE chain_code=?", (chain_code,)).fetchone()
        result = _row_to_dict(row)
    finally:
        if own:
            conn.close()
    audit(
        "chain_ledger", int(result.get("id") or 0), "imprint_outbound",
        f"蜜仓出库链码 {chain_code} 烙入蜂群切流账册（{fill_no}）", actor,
    )
    return result


def outbound_chains_for(
    *,
    fill_no: str | None = None,
    fill_id: int | None = None,
    conn=None,
) -> list[dict[str, Any]]:
    """读「已出库集合」中某灌装批的全部现行链码引用（择链码读引用）。"""
    sql = (
        "SELECT * FROM chain_ledger WHERE chain_kind=? AND state=? "
        "AND ref_table='fill_batch'"
    )
    args: list[Any] = [OUTBOUND_KIND, STATE_IMPRINTED]
    clauses = []
    if fill_no is not None:
        clauses.append("ref_no=?")
        args.append(fill_no)
    if fill_id is not None:
        clauses.append("fill_id=?")
        args.append(fill_id)
    if not clauses:
        return []
    sql += " AND (" + " OR ".join(clauses) + ") ORDER BY id ASC"
    own = conn is None
    if own:
        conn = connect()
    try:
        rows = conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]
    finally:
        if own:
            conn.close()


def outbound_chain_map(fill_nos: Iterable[str] | None = None) -> dict[str, dict[str, Any]]:
    """fill_no -> 首条现行出库链码（列表批量读用）。"""
    with connect() as conn:
        if fill_nos is not None:
            nos = [n for n in fill_nos if n]
            if not nos:
                return {}
            ph = ", ".join("?" for _ in nos)
            rows = conn.execute(
                "SELECT * FROM chain_ledger WHERE chain_kind=? AND state=? "
                f"AND ref_table='fill_batch' AND ref_no IN ({ph}) ORDER BY id ASC",
                [OUTBOUND_KIND, STATE_IMPRINTED, *nos],
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM chain_ledger WHERE chain_kind=? AND state=? "
                "AND ref_table='fill_batch' ORDER BY id ASC",
                (OUTBOUND_KIND, STATE_IMPRINTED),
            ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = dict(r)
        out.setdefault(str(d["ref_no"]), d)
    return out


def label_chain_map() -> dict[str, dict[str, Any]]:
    """label_no -> 现行出库链码（标签列表/详情读引用用）。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM chain_ledger WHERE chain_kind=? AND state=? "
            "AND label_no IS NOT NULL AND label_no != '' ORDER BY id ASC",
            (OUTBOUND_KIND, STATE_IMPRINTED),
        ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = dict(r)
        out.setdefault(str(d["label_no"]), d)
    return out


# ---------------------------------------------------------------------------
# 回退封闸
# ---------------------------------------------------------------------------

def block_reason_for(fill_row: dict[str, Any], chains: list[dict[str, Any]] | None = None) -> str | None:
    """若该灌装批命中已出库集合，返回中文拒因；否则 None。"""
    status = str(fill_row.get("status") or "")
    fill_no = fill_row.get("fill_no")
    if chains is None and status == "已出库":
        chains = outbound_chains_for(fill_no=fill_no, fill_id=fill_row.get("id"))
    chain_code = chains[0]["chain_code"] if chains else None
    if status == "已出库" or chains:
        if chain_code:
            return (
                f"蜜仓出库链码 {chain_code} 已烙入蜂群切流账册并与 {fill_no} 同轨固化，"
                f"已出库蜜罐禁回退待灌（链码拒回刷；回退会把链码与灌装态对裂）"
            )
        return f"灌装批 {fill_no} 状态已出库，已出库蜜罐禁回退待灌"
    return None


def ensure_rollback_allowed(fill_row: dict[str, Any], target_status: str) -> None:
    """回退写口动写前的统一闸：仅拦「已出库 → 待灌」。"""
    if str(target_status) != "待灌":
        return
    reason = block_reason_for(fill_row)
    if reason:
        chains = outbound_chains_for(
            fill_no=fill_row.get("fill_no"), fill_id=fill_row.get("id")
        )
        raise RollbackBlocked(
            reason,
            chain_code=chains[0]["chain_code"] if chains else None,
            fill_no=str(fill_row.get("fill_no") or ""),
            status=str(fill_row.get("status") or ""),
        )


def record_rollback_attempt(
    *,
    fill_id: int,
    fill_no: str,
    from_status: str | None,
    to_status: str,
    verdict: str,
    actor: str,
    reason: str = "",
    chain_code: str | None = None,
    conn=None,
) -> int:
    """写回退簿一条轨（accepted/idempotent/rejected），返回行 id。"""
    ts = now_iso()
    own = conn is None
    if own:
        conn = connect()
    try:
        cur = conn.execute(
            "INSERT INTO rollback_log(fill_id, fill_no, from_status, to_status, chain_code, "
            "verdict, reason, actor, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (fill_id, fill_no, from_status, to_status, chain_code, verdict, reason, actor, ts),
        )
        if own:
            conn.commit()
        return int(cur.lastrowid)
    finally:
        if own:
            conn.close()


def rollback_lamp(fill: dict[str, Any] | None, chains: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """回退齐套灯（readiness check 形状）：出库链码一律红，其余按态给绿/中性。"""
    base = {
        "code": "rollback_pending",
        "title": "回退待灌闸",
        "chain_code": None,
        "blocked_reason": None,
        "rollback": "na",
    }
    if not fill:
        base.update(ok=True, rollback="na", detail="尚无灌装批，回退闸不适用")
        return base
    reason = block_reason_for(fill, chains)
    if reason:
        code = None
        if chains:
            code = chains[0].get("chain_code")
        base.update(
            ok=False,
            rollback="blocked",
            chain_code=code,
            blocked_reason=reason,
            detail=reason,
        )
        return base
    status = str(fill.get("status") or "")
    if status == "待灌":
        base.update(
            ok=True,
            rollback="idempotent",
            detail="该批已在待灌；重复回退按幂等单轨处理，不新增正式行",
        )
        return base
    base.update(
        ok=True,
        rollback="allowed",
        detail=f"当前状态「{status or '未知'}」未命中已出库链码集合，可回退待灌（单轨条件写）",
    )
    return base


def fill_read_model(fill_row: dict[str, Any], chain: dict[str, Any] | None = None) -> dict[str, Any]:
    """给灌装行附加出库读模型字段（列表/详情/联读对读一致）。"""
    row = dict(fill_row)
    chain = chain or {}
    code = chain.get("chain_code")
    blocked_reason = block_reason_for(row, [chain] if chain else None)
    row["outbound_chain_code"] = code
    row["outbound"] = bool(str(row.get("status") or "") == "已出库" or chain)
    row["rollback_blocked"] = bool(blocked_reason)
    row["rollback_reason"] = blocked_reason or ""
    return row
