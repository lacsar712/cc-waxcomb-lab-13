/* 蜂巢脾蜜检 · 标签封存（waxcomb-13：出库链码贴码引用对读，已封存贴码禁回改） */
(function () {
  const api = "/api/labels";
  const title = "标签封存";
  const AUTO_SHIFT = "SH-勐海-01";

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));
  }

  function statusChip(st) {
    const cls = st === "已封存" ? "chip ok" : (st === "草稿" ? "chip warn" : "chip");
    return `<span class="${cls}">${esc(st || "未知")}</span>`;
  }

  function renderBoard(rows) {
    const el = document.getElementById("data-table");
    if (!el) return;
    if (!rows || !rows.length) { el.innerHTML = '<p class="muted">暂无数据</p>'; return; }
    let html = '<table><thead><tr>' +
      "<th>ID</th><th>标签号</th><th>灌装号</th><th>批次码 / 出库链码</th>" +
      "<th>状态</th><th>链码账册</th><th>备注</th></tr></thead><tbody>";
    rows.forEach((r) => {
      const code = r.outbound_chain_code || (r.fill_no === "FL-勐海-01" ? r.batch_code : "");
      const locked = !!r.chain_locked || (code && r.status === "已封存");
      const book = code
        ? `<span class="chip ${locked ? "warn" : "ok"}">${locked ? "已烙·封存锁·拒回刷" : "链码在册"}</span>`
        : '<span class="muted">无出库链码</span>';
      html += `<tr class="${r.outbound ? "row-outbound" : ""}">` +
        `<td>${esc(r.id)}</td>` +
        `<td><strong>${esc(r.label_no)}</strong></td>` +
        `<td>${esc(r.fill_no)}${r.fill_status ? `<div class="muted" style="font-size:.78rem">灌装态：${esc(r.fill_status)}</div>` : ""}</td>` +
        `<td class="chain-code" style="font-family:ui-monospace,Menlo,Consolas,monospace;font-size:.82rem">${esc(r.batch_code || "")}</td>` +
        `<td>${statusChip(r.status)}</td>` +
        `<td>${book}${code ? `<div class="muted" style="font-size:.78rem">${esc(code)}</div>` : ""}</td>` +
        `<td>${esc(r.note || "")}</td>` +
        `</tr>`;
    });
    html += "</tbody></table>";
    el.innerHTML = html;
  }

  async function refresh() {
    const rows = await WX.get(api);
    renderBoard(rows.items || []);
    const sum = await WX.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function cross(shift) {
    const out = await WX.get("/api/gate/snapshot?shift_no=" + encodeURIComponent(shift));
    document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
    const readyBox = document.getElementById("readiness-box");
    if (readyBox) WX.renderReadiness(readyBox, out.readiness);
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
        await cross(shift);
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
        const input = document.getElementById("cross-shift");
        if (input) input.value = AUTO_SHIFT;
        await cross(AUTO_SHIFT);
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
