/* 罐头杀菌釜台 · 商检抽样 */
(function () {
  const api = "/api/inspections";
  const title = "商检抽样";
  async function refresh() {
    const rows = await CR.get(api);
    CR.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await CR.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }
  function bind() {
    CR.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CR.flash(e, true));
    document.getElementById("btn-judge").onclick = async () => {
      try {
        const batch = document.getElementById("judge-batch").value.trim();
        if (!batch) throw new Error("先填装罐批号");
        const view = await CR.get("/api/insp/judgement?batch_no=" + encodeURIComponent(batch));
        const red = !view.insp_green;
        document.getElementById("judge-out").innerHTML =
          `<div class="readiness-card ${red ? "blocked" : ""}">` +
          `<div class="status-pill">判定结论 ${view.judgement}</div>` +
          `<p>商检号：${view.insp_no || "无"} · 指纹：${view.insp_fingerprint}</p>` +
          `<p>${red ? '<span class="chip warn">商检红灯</span>' : '<span class="chip ok">商检绿灯</span>'}` +
          ` 开验权：${view.open_incu_allowed ? "可开" : "禁开"}</p>` +
          `<p class="muted">本档只读，字段 ${(view.readonly_fields || []).join("、")} 不可在此改；` +
          `拒因：${view.open_incu_blocked_reason || "无"}</p></div>`;
      } catch (ex) {
        CR.flash(ex, true);
      }
    };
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
