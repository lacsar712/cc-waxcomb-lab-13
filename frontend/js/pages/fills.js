/* 蜂巢脾蜜检 · 灌装批（waxcomb-13：出库链码回退封闸 · 列表对出库/详情对旗） */
(function () {
  const api = "/api/fills";
  const title = "灌装批";
  const AUTO_DETAIL_NO = "FL-勐海-01";

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));
  }

  function statusChip(st) {
    const cls = st === "已出库" ? "chip warn" : (st === "待灌" ? "chip ok" : "chip");
    return `<span class="${cls}">${esc(st || "未知")}</span>`;
  }

  function lampChip(r) {
    if (r.rollback_blocked || r.status === "已出库") {
      return `<span class="chip warn" title="${esc(r.rollback_reason || "已出库蜜罐禁回退待灌")}">回退闸·红：出库禁回</span>`;
    }
    if (r.status === "待灌") return `<span class="chip">回退闸·中性：已在待灌</span>`;
    return `<span class="chip ok">回退闸·绿：可回待灌</span>`;
  }

  async function refresh() {
    const data = await WX.get(api);
    const rows = data.items || [];
    renderBoard(rows);
    const sum = await WX.get(api + "/summary");
    const box = document.getElementById("summary-box");
    if (box) box.textContent = JSON.stringify(sum, null, 2);
    const auto = rows.find((r) => r.fill_no === AUTO_DETAIL_NO);
    if (auto) loadDetail(auto.id, true).catch((e) => WX.flash(e, true));
  }

  function renderBoard(rows) {
    const el = document.getElementById("fill-board");
    if (!el) return;
    if (!rows.length) { el.innerHTML = '<p class="muted">暂无数据</p>'; return; }
    const canWrite = WX.isDispatcher();
    let html = '<table class="fill-board-table"><thead><tr>' +
      "<th>ID</th><th>灌装号</th><th>班次号</th><th>升数</th><th>状态</th>" +
      "<th>蜜仓出库链码</th><th>回退齐套灯</th><th>操作</th>" +
      "</tr></thead><tbody>";
    rows.forEach((r) => {
      const blocked = !!(r.rollback_blocked || r.status === "已出库");
      const code = r.outbound_chain_code || "";
      const btnLabel = blocked ? "点回待灌（出库封闸）" : "回退待灌";
      html += `<tr data-id="${r.id}" class="${blocked ? "row-outbound" : ""}">` +
        `<td>${esc(r.id)}</td>` +
        `<td><strong>${esc(r.fill_no)}</strong></td>` +
        `<td>${esc(r.shift_no)}</td>` +
        `<td>${esc(r.liters)}</td>` +
        `<td>${statusChip(r.status)}</td>` +
        `<td class="chain-code">${code ? esc(code) : '<span class="muted">—</span>'}</td>` +
        `<td>${lampChip(r)}<div class="rb-reason" id="rb-reason-${r.id}"></div></td>` +
        `<td class="rb-actions">` +
        `<button type="button" class="rb-btn ${blocked ? "rb-locked" : ""}" data-rollback="${r.id}" data-no="${esc(r.fill_no)}" ${canWrite ? "" : "disabled"}>${btnLabel}</button>` +
        `<button type="button" class="detail-btn" data-detail="${r.id}">详情对读</button>` +
        `</td></tr>`;
    });
    html += "</tbody></table>";
    el.innerHTML = html;
    el.querySelectorAll("[data-rollback]").forEach((btn) => {
      btn.onclick = () => onRollback(btn);
    });
    el.querySelectorAll("[data-detail]").forEach((btn) => {
      btn.onclick = () => loadDetail(btn.getAttribute("data-detail")).catch((e) => WX.flash(e, true));
    });
  }

  async function onRollback(btn) {
    const id = btn.getAttribute("data-rollback");
    const no = btn.getAttribute("data-no");
    const reasonBox = document.getElementById("rb-reason-" + id);
    if (reasonBox) reasonBox.textContent = "调度同窗点回待灌，正在过回退闸…";
    btn.disabled = true;
    try {
      // 调度席「点回待灌」走既有状态写口；服务端 chain_book 封闸 + 单轨并发控制。
      const data = await WX.post(api + "/" + id + "/status", { status: "待灌", reason: "灌装批页调度回退" });
      WX.flash("灌装批 " + no + " 已回退待灌（单轨）", false);
      if (reasonBox) reasonBox.textContent = "";
      await refresh();
      return data;
    } catch (ex) {
      // 灌装列表读拒因：把服务端结构化拒因就地钉在该行，并走顶部 flash。
      const msg = (ex && ex.message) ? ex.message : String(ex);
      if (reasonBox) reasonBox.textContent = "拒因：" + msg;
      WX.flash("回退被拒 · " + no + "：" + msg, true);
      btn.disabled = false;
      btn.textContent = btn.classList.contains("rb-locked") ? "点回待灌（出库封闸）" : "回退待灌";
      return null;
    }
  }

  function lampHtml(lamp) {
    if (!lamp) return "";
    const cls = lamp.ok ? "ok" : "warn";
    const word = lamp.ok ? "绿·可回退/幂等" : "红·禁止回退";
    const code = lamp.chain_code ? `（链码 ${esc(lamp.chain_code)}）` : "";
    return `<div class="readiness-card ${lamp.ok ? "" : "blocked"} lamp-line">` +
      `<div class="status-pill">${esc(lamp.title || "回退待灌闸")} ${code}</div>` +
      `<div class="chip ${cls}">${word}</div><p class="muted">${esc(lamp.detail || "")}</p></div>`;
  }

  async function loadDetail(id, silent) {
    const box = document.getElementById("fill-detail");
    if (!box) return;
    const d = await WX.get(api + "/" + id);
    const it = d.item || {};
    const chains = d.chains || [];
    const chainHtml = chains.length
      ? '<ul class="chain-refs">' + chains.map((c) =>
          `<li><span class="chip warn">${esc(c.chain_kind || "链码")}</span> ` +
          `<span class="chain-code">${esc(c.chain_code)}</span> · ${esc(c.state || "")} · 轨 ${esc(c.track || "")} · ${esc(c.note || "")}</li>`
        ).join("") + "</ul>"
      : '<p class="muted">账册无现行出库链码引用。</p>';
    box.className = "detail-card";
    box.innerHTML =
      `<div class="detail-grid">` +
      `<div><div class="k">灌装号</div><div class="v">${esc(it.fill_no)}</div></div>` +
      `<div><div class="k">状态（详情对出库旗）</div><div class="v">${statusChip(it.status)} ` +
        (it.outbound ? '<span class="chip warn">出库旗=True</span>' : '<span class="chip ok">出库旗=False</span>') + `</div></div>` +
      `<div><div class="k">班次</div><div class="v">${esc(it.shift_no)}</div></div>` +
      `<div><div class="k">升数</div><div class="v">${esc(it.liters)}</div></div>` +
      `<div><div class="k">出库链码</div><div class="v chain-code">${esc(it.outbound_chain_code || "—")}</div></div>` +
      `<div><div class="k">回退阻断</div><div class="v">${it.rollback_blocked ? '<span class="chip warn">True</span>' : '<span class="chip ok">False</span>'}</div></div>` +
      `</div>` +
      lampHtml(d.rollback) +
      `<p class="k">链码引用（蜂群切流账册）</p>` + chainHtml +
      (silent ? "" : `<pre class="mono" style="max-height:260px;overflow:auto">${esc(JSON.stringify(d, null, 2))}</pre>`);
  }

  function bind() {
    WX.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => WX.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await WX.post(api, body);
        WX.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) {
        WX.flash(ex, true);
      }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const shift = document.getElementById("cross-shift").value.trim();
        const out = await WX.get("/api/gate/snapshot?shift_no=" + encodeURIComponent(shift));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        const readyBox = document.getElementById("readiness-box");
        if (readyBox) WX.renderReadiness(readyBox, out.readiness);
      } catch (ex) {
        WX.flash(ex, true);
      }
    };
  }

  function start() {
    bind();
    setTimeout(async () => {
      try {
        await WX.boot(title);
        await refresh();
      } catch (e) {
        WX.flash(e, true);
      }
    }, 50);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
