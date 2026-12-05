/* 罐头杀菌釜台 · 保温试验 */
(function () {
  const api = "/api/incubations";
  const title = "保温试验";
  async function refresh() {
    const rows = await CR.get(api);
    CR.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "rail", "insp_ref", "note"]);
    const sum = await CR.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  async function reconcile() {
    const batch = document.getElementById("recon-batch").value.trim();
    const out = document.getElementById("recon-out");
    if (!batch) { CR.flash("先填装罐批号", true); return; }
    const [recon, inspView, shadow] = await Promise.all([
      CR.get("/api/incu/reconcile?batch_no=" + encodeURIComponent(batch)),
      CR.get("/api/insp/judgement?batch_no=" + encodeURIComponent(batch)),
      CR.get("/api/incu/shadow?batch_no=" + encodeURIComponent(batch)),
    ]);
    const red = !recon.insp_green;
    const chip = red ? '<span class="chip warn">商检红灯 · 禁开保温</span>' : '<span class="chip ok">商检绿灯 · 可开保温</span>';
    const reason = recon.blocked_reason ? `<p class="muted">拒因：${recon.blocked_reason}</p>` : "";
    const running = recon.in_progress && recon.in_progress.length
      ? "<ul class=\"hint-list\">" + recon.in_progress.map(r => `<li>${r.incu_no} · ${r.status} · ${r.rail || "未绑轨"}</li>`).join("") + "</ul>"
      : "<p class=\"muted\">无进行中保温票</p>";
    out.innerHTML =
      `<div class="readiness-card ${red ? "blocked" : ""}"><div class="status-pill">保温对账</div>${chip}${reason}</div>` +
      `<div class="readiness-grid">` +
      `<div class="readiness-card ${red ? "blocked" : ""}"><div class="status-pill">商检详情（只读判定档）</div>` +
      `<p>结论：${inspView.judgement} · 指纹 ${inspView.insp_fingerprint}</p>` +
      `<p class="muted">只读字段：${(inspView.readonly_fields || []).join("、")}；开验权：${inspView.open_incu_allowed ? "可开" : "禁开"}</p></div>` +
      `<div class="readiness-card"><div class="status-pill">现行保温簿（正式集合轨）</div>${running}` +
      `<p class="muted">旧影封存：${recon.archived_legacy} 条 · 双轨 ${shadow.dual_track ? "已开" : "未开"}</p></div>` +
      `</div>`;
  }
  function bind() {
    CR.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CR.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await CR.post(api, body);
        CR.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) {
        CR.flash(ex, true);
      }
    };
    document.getElementById("btn-recon").onclick = () => reconcile().catch((e) => CR.flash(e, true));
    document.getElementById("btn-shadow").onclick = async () => {
      try {
        const batch = document.getElementById("recon-batch").value.trim();
        if (!batch) throw new Error("先填装罐批号");
        await CR.post("/api/incu/archive", { batch_no: batch });
        CR.flash("旧影已只读归档封存，现行保温簿改读新集", false);
        await reconcile();
        await refresh();
      } catch (ex) {
        CR.flash(ex, true);
      }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const pile = document.getElementById("cross-batch").value.trim();
        const out = await CR.get("/api/gate/snapshot?batch_no=" + encodeURIComponent(pile));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        const readyBox = document.getElementById("readiness-box");
        if (readyBox) CR.renderReadiness(readyBox, out.readiness);
      } catch (ex) {
        CR.flash(ex, true);
      }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try {
        await CR.boot(title);
        await refresh();
      } catch (e) {
        CR.flash(e, true);
      }
    }, 50);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
