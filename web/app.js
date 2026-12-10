/* GT Telecaller console. Plain JS + GSAP (animation) + Lucide (icons). No build step. */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = (n) => "₹" + Math.round(Number(n || 0)).toLocaleString("en-IN");
const ic = (name) => `<i data-lucide="${name}"></i>`;
const icons = () => window.lucide && lucide.createIcons();
const hasGsap = !!window.gsap;
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
if (hasGsap) { if (window.Flip) gsap.registerPlugin(Flip); if (reduced) gsap.globalTimeline.timeScale(50); }
const G = hasGsap ? gsap : { to: () => { }, from: () => { }, fromTo: () => { }, set: () => { } };

const LANG_COLORS = { Hindi: "#fb923c", English: "#60a5fa", Tamil: "#f472b6", Telugu: "#34d399", Marathi: "#c084fc", Gujarati: "#fbbf24", Kannada: "#f87171", Malayalam: "#2dd4bf", Bengali: "#a78bfa", Odia: "#94a3b8", Assamese: "#a3e635" };
const hue = (s) => [...String(s)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
const initials = (n) => String(n || "?").split(/\s+/).filter(Boolean).map(w => w[0]).slice(0, 2).join("").toUpperCase();
const avatar = (r, cls = "") => `<span class="avatar ${cls}" style="--h:${hue(r?.retailer_id || r?.name || "x")}">${esc(initials(r?.name))}</span>`;
const isDNC = (e) => !!e && !e.eligible && /do-not-call/i.test(e.blocked_reason || "");
const blockTag = (e) => !e || e.eligible ? "" : ` <span class="tag ${isDNC(e) ? "bad" : "warn"}">${esc(isDNC(e) ? "do-not-call" : (e.blocked_reason || "skipped").toLowerCase())}</span>`;
const langTag = (l) => `<span class="lang"><i style="background:${LANG_COLORS[l] || "#888"}"></i>${esc(l)}</span>`;

const S = {
  plan: [], health: {}, page: null, rid: "R023", callId: null, es: null, mode: "text", waiting: false, streamEl: null,
  toolN: 0, timer: null, t0: 0, cartSkus: new Set(), q: { filter: "all", lang: "", slot: "", text: "", limit: 12 },
  rec: { kind: "orders", rows: [] }, dqFilter: "",
};

/* ------------------------------------------------------------------ utils */
async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) {
    let d; try { d = await r.json(); } catch { d = await r.text(); }
    const msg = typeof d === "string" ? d : (typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail ?? d));
    throw new Error(msg);
  }
  return r.json();
}
function countUp(el, to, { dec = 0, prefix = "", dur = 1.1 } = {}) {
  const o = { v: Number(el.dataset.v || 0) };
  el.dataset.v = to;
  const fmt = (v) => prefix + (prefix === "₹" ? Math.round(v).toLocaleString("en-IN") : v.toFixed(dec));
  if (!hasGsap) { el.textContent = fmt(Number(to)); return; }
  gsap.to(o, { v: to, duration: dur, ease: "power3.out", onUpdate: () => { el.textContent = fmt(o.v); } });
}
function reveal(root, sel = "[data-anim]") {
  const els = $$(sel, root);
  if (els.length) G.fromTo(els, { y: 18, opacity: 0 }, { y: 0, opacity: 1, duration: .6, stagger: .06, ease: "power3.out", clearProps: "transform,opacity" });
}
function toast(title, body = "", kind = "info", icon) {
  const ico = icon || { ok: "check-circle-2", warn: "alert-triangle", bad: "x-circle", info: "info" }[kind] || "info";
  const t = document.createElement("div"); t.className = `toast ${kind}`;
  t.innerHTML = `<span class="toast-ic">${ic(ico)}</span><div><b>${esc(title)}</b>${body ? `<small>${esc(body)}</small>` : ""}</div>`;
  $("#toasts").appendChild(t); icons();
  G.fromTo(t, { x: 60, opacity: 0, scale: .96 }, { x: 0, opacity: 1, scale: 1, duration: .5, ease: "back.out(1.6)" });
  setTimeout(() => hasGsap ? gsap.to(t, { x: 60, opacity: 0, duration: .35, ease: "power2.in", onComplete: () => t.remove() }) : t.remove(), 4600);
}
function confetti() {
  if (!hasGsap || reduced) return;
  const box = $("#confetti"), colors = ["#8DB9F0", "#F5B69E", "#E9E8F8", "#B9D3F6", "#F9CDBB", "#C9C6F2"];
  for (let i = 0; i < 90; i++) {
    const p = document.createElement("i");
    p.style.background = colors[i % colors.length]; p.style.left = (40 + Math.random() * 20) + "vw"; p.style.top = "60vh";
    box.appendChild(p);
    gsap.timeline({ onComplete: () => p.remove() })
      .to(p, { x: (Math.random() - .5) * 900, y: -300 - Math.random() * 500, rotation: Math.random() * 720, duration: 1 + Math.random() * .6, ease: "power3.out" })
      .to(p, { y: "+=900", opacity: 0, rotation: "+=360", duration: 1.6, ease: "power1.in" });
  }
}

/* ------------------------------------------------------------------ router */
const PAGES = ["plan", "call", "records", "dq"];
function route() { const p = location.hash.slice(1); show(PAGES.includes(p) ? p : "plan"); }
function show(page) {
  if (S.page === page) return;
  const prev = S.page ? $(`#page-${S.page}`) : null, next = $(`#page-${page}`);
  S.page = page;
  $$("#nav a").forEach(a => a.classList.toggle("on", a.dataset.page === page));
  moveGlider();
  const enter = () => {
    $$(".page").forEach(p => p.classList.toggle("on", p === next));
    window.scrollTo(0, 0);
    reveal(next);
    if (page === "records") loadRecords();
    if (page === "dq") loadDQ();
    if (page === "call") { requestAnimationFrame(moveTabGlider); if (!S.callId) loadBrief(); }
  };
  if (prev && hasGsap) gsap.to(prev, { opacity: 0, y: -8, duration: .16, ease: "power2.in", onComplete: () => { gsap.set(prev, { clearProps: "all" }); enter(); } });
  else enter();
}
function moveGlider() {
  const a = $("#nav a.on"), g = $(".nav-glider");
  if (!a || !g) return;
  if (hasGsap) gsap.to(g, { y: a.offsetTop, height: a.offsetHeight, opacity: 1, duration: .45, ease: "power3.out" });
  else g.style.cssText = `transform:translateY(${a.offsetTop}px);height:${a.offsetHeight}px;opacity:1`;
}
window.addEventListener("hashchange", route);
window.addEventListener("resize", () => { moveGlider(); moveTabGlider(); });

/* ------------------------------------------------------------------ theme + health */
$("#theme").onclick = () => {
  const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = t; localStorage.setItem("theme", t);
};
async function loadHealth() {
  try {
    const h = S.health = await api("/api/health");
    const ok = h.llm === "ok", chain = (h.llm_chain || h.model || "").split(",").map(s => s.trim()).filter(Boolean);
    $("#sys").innerHTML = `
      <div class="sys-row" title="${esc(h.llm)}"><span class="dot ${ok ? "ok" : "warn"}"></span><span>AI ${ok ? "online" : "needs a key"} <small>${esc(chain.join(" → "))}</small></span></div>
      <div class="sys-row"><span class="dot ${h.voice ? "ok" : "warn"}"></span><span>Voice ${h.voice ? "online" : "off"} <small>${h.voice ? "Sarvam" : "needs SARVAM_API_KEY"}</small></span></div>
      <div class="sys-row"><span class="dot ${h.db ? "ok" : "bad"}"></span><span>Data as of ${esc(h.as_of)}</span></div>`;
    if (!ok) toast("AI isn't connected", "Plan and briefs work. Live calls need SARVAM_API_KEY or GEMINI_API_KEY in .env.", "warn");
  } catch { $("#sys").innerHTML = `<div class="sys-row"><span class="dot bad"></span><span>Server unreachable</span></div>`; }
}

/* ------------------------------------------------------------------ TODAY */
async function loadPlan() {
  S.plan = await api("/api/plan");
  const el = S.plan.filter(e => e.eligible), blocked = S.plan.filter(e => !e.eligible);
  const overdue = el.filter(e => e.overdue_ratio >= 1).length, hv = el.filter(e => e.value_pct >= .75).length;
  const langs = [...new Set(el.map(e => e.language))];
  const asOf = S.health.as_of ? new Date(S.health.as_of + "T00:00:00") : null;
  $("#hero-date").textContent = asOf ? asOf.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" }) : "Today";
  $("#hero-sub").innerHTML = `<b>${el.length} shops</b> across <b>${langs.length} languages</b> need a call, and <b>${overdue}</b> are overdue for their usual order. The agent calls each shop in its own language, inside its preferred time window.`;

  const kpis = [
    ["phone-outgoing", "Shops to call", el.length, `${langs.length} languages`, "#8DB9F0"],
    ["alarm-clock", "Overdue for an order", overdue, `${Math.round(100 * overdue / Math.max(1, el.length))}% of the queue`, "#fb7185"],
    ["gem", "High-value accounts", hv, "top 25% by purchase value", "#F5B69E"],
    ["gauge", "Average priority", el.reduce((s, e) => s + (e.priority || 0), 0) / Math.max(1, el.length), "0 = can wait · 1 = call first", "#34d399", 2],
    ["shield-ban", "Not in today's queue", blocked.length, `${blocked.filter(isDNC).length} do-not-call · ${blocked.length - blocked.filter(isDNC).length} already called`, "#fbbf24"],
  ];
  $("#kpis").innerHTML = kpis.map(([i, l, v, s, c, d]) => `<div class="kpi" style="--kc:${c}"><div class="kpi-top"><span class="kpi-ic">${ic(i)}</span></div>
    <div class="kpi-label">${l}</div><div class="kpi-val" data-to="${v}" data-dec="${d || 0}">0</div><div class="kpi-sub">${s}</div></div>`).join("");
  $$("#kpis .kpi-val").forEach(e => countUp(e, +e.dataset.to, { dec: +e.dataset.dec }));
  G.fromTo("#kpis .kpi", { y: 20, opacity: 0 }, { y: 0, opacity: 1, duration: .6, stagger: .07, ease: "power3.out", clearProps: "transform,opacity" });

  renderSlots(el);
  $("#weights").innerHTML = [["Overdue vs usual purchase cycle", 45], ["Account value", 30], ["Stock available for their basket", 20], ["Cross-sell opportunity", 5]]
    .map(([l, w]) => `<div class="w-row"><span>${l}</span><b>${w}%</b><div class="w-track"><div class="w-fill" style="width:${w}%"></div></div></div>`).join("");
  G.fromTo("#weights .w-fill", { scaleX: 0 }, { scaleX: 1, duration: 1.1, stagger: .1, ease: "power3.out", delay: .2 });

  const langCount = {}; el.forEach(e => langCount[e.language] = (langCount[e.language] || 0) + 1);
  $("#q-langs").innerHTML = `<button class="chip ${S.q.lang ? "" : "on"}" data-l="">All languages <span class="n">${el.length}</span></button>` +
    Object.entries(langCount).sort((a, b) => b[1] - a[1]).map(([l, n]) => `<button class="chip ${S.q.lang === l ? "on" : ""}" data-l="${esc(l)}"><i class="ld" style="background:${LANG_COLORS[l] || "#888"}"></i>${esc(l)} <span class="n">${n}</span></button>`).join("");
  renderQueue(true);

  $("#blocked-n").textContent = blocked.length;
  $("#blocked-list").innerHTML = blocked.map(e => `<div class="blocked-row">${avatar(e, "sm")}<b>${esc(e.name)}</b><span class="muted">${esc(e.retailer_id)} · ${esc(e.city)}</span><span class="spacer"></span><span class="tag ${isDNC(e) ? "bad" : "warn"}">${ic(isDNC(e) ? "ban" : "clock")}${esc(e.blocked_reason)}</span></div>`).join("");
  icons();
  if (!S.callId) syncWho();
}

function renderSlots(el) {
  const by = {}; el.forEach(e => { if (e.slot) by[e.slot] = (by[e.slot] || 0) + 1; });
  const slots = Object.keys(by).filter(s => /^\d/.test(s)).sort();
  const spill = Object.keys(by).filter(s => !/^\d/.test(s)).reduce((n, s) => n + by[s], 0);
  const max = Math.max(1, ...slots.map(s => by[s]));
  $("#slots").innerHTML = slots.map(s => `<div class="bar-col" data-slot="${s}" title="${by[s]} calls at ${s}"><div class="bar" style="height:${(by[s] / max) * 130}px"><span class="bar-n">${by[s]}</span></div><span class="bar-t">${s}</span></div>`).join("")
    + (spill ? `<div class="bar-col spill" data-slot="spill" title="Today's slots are full, these roll to tomorrow"><div class="bar" style="height:130px"><span class="bar-n">${spill}</span></div><span class="bar-t">Tomorrow</span></div>` : "");
  G.fromTo("#slots .bar", { scaleY: 0 }, { scaleY: 1, duration: .9, stagger: .035, ease: "elastic.out(1, .75)", delay: .15 });
}
$("#slots").addEventListener("click", e => {
  const c = e.target.closest(".bar-col"); if (!c) return;
  S.q.slot = S.q.slot === c.dataset.slot ? "" : c.dataset.slot;
  $$("#slots .bar-col").forEach(b => b.classList.toggle("on", b.dataset.slot === S.q.slot));
  $("#slots").classList.toggle("filtered", !!S.q.slot);
  S.q.limit = 12; renderQueue(true);
});

function queueRows() {
  const q = S.q, t = q.text.toLowerCase();
  let rank = 0;
  return S.plan.filter(e => e.eligible).map(e => ({ ...e, rank: ++rank })).filter(e =>
    (!t || `${e.retailer_id} ${e.name} ${e.city}`.toLowerCase().includes(t)) && (!q.lang || e.language === q.lang) &&
    (q.filter !== "overdue" || e.overdue_ratio >= 1) && (q.filter !== "value" || e.value_pct >= .75) &&
    (!q.slot || (q.slot === "spill" ? !/^\d/.test(e.slot || "") : e.slot === q.slot)));
}
function renderQueue(animate) {
  const rows = queueRows(), shown = rows.slice(0, S.q.limit);
  const head = `<div class="q-row q-head"><span>#</span><span>Shop</span><span>Language</span><span>Slot</span><span class="c-prio">Priority</span><span>Why now</span><span></span></div>`;
  $("#queue").innerHTML = head + (shown.map(e => {
    const reasons = e.reasons || [], over = reasons.find(r => r.includes("overdue")), rest = reasons.filter(r => r !== over);
    const p = Math.round((e.priority || 0) * 100);
    return `<div class="q-row" data-rid="${e.retailer_id}">
      <span class="rank ${e.rank <= 5 ? "top" : ""}">${e.rank}</span>
      <span class="shop">${avatar(e)}<span class="shop-text"><b>${esc(e.name)}</b><small>${esc(e.retailer_id)} · ${esc(e.city)}</small></span></span>
      <span>${langTag(e.language)}</span>
      <span class="slot"><b>${/^\d/.test(e.slot || "") ? esc(e.slot) : "Tomorrow"}</b><small>${esc(e.window)}</small></span>
      <span class="prio c-prio"><span class="ring" style="--p:${p};--c:${p >= 80 ? "#fb7185" : p >= 60 ? "#F5B69E" : "#8DB9F0"}"><span>${p}</span></span></span>
      <span class="why">${over ? `<span class="over">${ic("trending-up")}${esc(over.replace(" (overdue)", ""))}</span>` : ""}${rest.map(r => `<span class="${r.startsWith("OOS") ? "oos" : ""}" title="${esc(r)}">${esc(r)}</span>`).join("")}</span>
      <span class="q-actions"><button class="btn ghost sm" data-act="brief">${ic("notebook-text")}Brief</button><button class="btn primary sm" data-act="call">${ic("phone")}Call</button></span>
    </div>`;
  }).join("") || `<div class="empty-list">No shops match these filters.</div>`);
  $("#queue-sub").textContent = `${rows.length} shop${rows.length === 1 ? "" : "s"} · ordered by priority`;
  $("#q-count").textContent = rows.length ? `Showing ${shown.length} of ${rows.length}` : "";
  $("#q-more").hidden = shown.length >= rows.length;
  icons();
  if (animate) G.fromTo("#queue .q-row:not(.q-head)", { y: 10, opacity: 0 }, { y: 0, opacity: 1, duration: .45, stagger: .025, ease: "power2.out", clearProps: "transform,opacity" });
}
$("#queue").addEventListener("click", e => {
  const row = e.target.closest(".q-row[data-rid]"); if (!row) return;
  const act = e.target.closest("[data-act]")?.dataset.act;
  if (act === "call") return pickRetailer(row.dataset.rid);
  openBriefDrawer(row.dataset.rid);
});
$("#q-more").onclick = () => {
  const before = S.q.limit; S.q.limit += 12; renderQueue(false);
  G.fromTo($$("#queue .q-row:not(.q-head)").slice(before), { y: 10, opacity: 0 }, { y: 0, opacity: 1, stagger: .03, duration: .4, clearProps: "transform,opacity" });
};
$("#q-search").addEventListener("input", e => { S.q.text = e.target.value; S.q.limit = 12; renderQueue(false); });
$("#q-seg").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; S.q.filter = b.dataset.f; $$("#q-seg button").forEach(x => x.classList.toggle("on", x === b)); S.q.limit = 12; renderQueue(true); });
$("#q-langs").addEventListener("click", e => { const b = e.target.closest(".chip"); if (!b) return; S.q.lang = b.dataset.l; $$("#q-langs .chip").forEach(x => x.classList.toggle("on", x === b)); S.q.limit = 12; renderQueue(true); });
$("#call-next").onclick = () => { const top = S.plan.find(e => e.eligible); if (top) pickRetailer(top.retailer_id); };
$("#reset").onclick = async () => {
  if (S.callId) return toast("A call is in progress", "End the call before resetting the demo data.", "warn");
  if (!confirm("Reset all demo data (orders, calls, records) to the original Excel snapshot?")) return;
  await api("/api/admin/reset", { method: "POST" }); toast("Demo data reset", "Back to the original Excel snapshot.", "ok"); loadPlan();
};

/* ------------------------------------------------------------------ brief (shared by drawer + studio) */
function stockTag(s) { s = String(s || ""); return `<span class="tag ${s.startsWith("out") ? "bad" : s.startsWith("low") ? "warn" : "ok"}">${esc(s)}</span>`; }
function briefHTML(b) {
  let h = `<div class="brief-stats"><div class="bstat"><small>Last order</small><b>${b.days_since_last_order} days ago</b></div>
    <div class="bstat"><small>Usual cycle</small><b>${b.purchase_freq_days} days</b></div><div class="bstat"><small>Segment</small><b>${esc(b.retailer.segment)}</b></div></div>
    <p class="sub">${esc(b.retailer.outlet_type)} · distributor ${esc(b.retailer.distributor_id)} · ${esc(b.retailer.city)}</p>`;
  if (b.open_complaints?.length) h += `<div class="sec">${ic("message-square-warning")}Open complaints</div>` + b.open_complaints.map(c => `<div class="sku" style="border-color:var(--bad)"><div class="sku-why">${esc(c.ticket_no || "")} ${esc(c.description || c.category || "")}</div></div>`).join("");
  if (b.pending_callback) h += `<div class="sec">${ic("phone-incoming")}Pending callback</div><div class="sku"><div class="sku-why">${esc(b.pending_callback.scheduled_for || "")} ${esc(b.pending_callback.reason || "")}</div></div>`;
  h += `<div class="sec">${ic("sparkles")}Talk track · top 3</div>` + b.talk_track.map(t => `<div class="sku" data-sku="${t.sku_id}">
      <div class="sku-top"><span class="sku-name">${esc(t.name)}</span><span class="in-badge">${ic("check")}in order</span></div>
      <div class="sku-nums"><span>Suggest <b>${t.suggested_qty}</b></span><span>Last <b>${t.last_qty}</b></span><span>${inr(t.unit_price_inr)}</span>${stockTag(t.stock)}</div>
      <div class="sku-why">${esc(t.why)}${t.note ? " · " + esc(t.note) : ""}</div></div>`).join("");
  if (b.cross_sell) h += `<div class="sec">${ic("plus-circle")}Cross-sell</div><div class="sku cross" data-sku="${b.cross_sell.sku_id}">
      <div class="sku-top"><span class="sku-name">${esc(b.cross_sell.name)}</span><span class="tag info">new for them</span><span class="in-badge">${ic("check")}in order</span></div>
      <div class="sku-nums"><span>Starter <b>${b.cross_sell.starter_qty}</b></span><span>${inr(b.cross_sell.unit_price_inr)}</span></div><div class="sku-why">${esc(b.cross_sell.reason)}</div></div>`;
  if (b.trade_up) h += `<div class="sec">${ic("arrow-up-circle")}Bigger pack</div><div class="sku cross" data-sku="${b.trade_up.sku_id || ""}"><div class="sku-name">${esc(b.trade_up.name)}</div><div class="sku-why">${esc(b.trade_up.pitch)}</div></div>`;
  if (b.other_regular_items?.length) h += `<div class="sec">${ic("list")}Other regular items</div>` + b.other_regular_items.map(t =>
    `<div class="other" data-sku="${t.sku_id}"><span><span class="o-name">${esc(t.name)}</span>${t.substitutes ? `<br><span class="o-alt">alternative: ${esc(t.substitutes.map(s => s.name).join(", "))}</span>` : ""}</span>
     <span class="o-right"><span class="in-badge">${ic("check")}</span><b>${t.suggested_qty}</b>${stockTag(t.stock)}</span></div>`).join("");
  return h;
}

/* ------------------------------------------------------------------ drawer */
function openDrawer(titleHTML, bodyHTML, footHTML = "") {
  $("#drawer-title").innerHTML = titleHTML; $("#drawer-body").innerHTML = bodyHTML; $("#drawer-foot").innerHTML = footHTML; icons();
  $("#drawer-body").scrollTop = 0;
  $("#scrim").hidden = false; $("#drawer").setAttribute("aria-hidden", "false");
  if (!hasGsap) { $("#drawer").style.cssText = "transform:none;visibility:visible"; return; }
  gsap.fromTo("#scrim", { opacity: 0 }, { opacity: 1, duration: .25 });
  gsap.fromTo("#drawer", { x: "110%", visibility: "visible" }, { x: "0%", duration: .55, ease: "expo.out" });
}
function closeDrawer() {
  if ($("#scrim").hidden) return;
  $("#drawer").setAttribute("aria-hidden", "true");
  if (!hasGsap) { $("#scrim").hidden = true; $("#drawer").style.cssText = ""; return; }
  gsap.to("#scrim", { opacity: 0, duration: .2, onComplete: () => { $("#scrim").hidden = true; } });
  gsap.to("#drawer", { x: "110%", duration: .35, ease: "power3.in", onComplete: () => gsap.set("#drawer", { visibility: "hidden" }) });
}
$("#drawer-close").onclick = closeDrawer; $("#scrim").onclick = closeDrawer;
async function openBriefDrawer(rid) {
  const e = S.plan.find(x => x.retailer_id === rid) || { retailer_id: rid, name: rid };
  openDrawer(`<div class="d-title">${avatar(e, "xl")}<div><b>${esc(e.name)}</b><small>${esc(rid)} · ${esc(e.city || "")} · ${esc(e.language || "")}</small></div></div>`,
    `<p class="sub">Loading brief…</p>`,
    isDNC(e) ? `<span class="tag bad">${ic("ban")}Do-not-call</span>` : `<button class="btn ghost" id="d-close">Close</button><button class="btn primary" id="d-call">${ic("phone")}Call this shop</button>`);
  const dc = $("#d-close"), dcall = $("#d-call");
  if (dc) dc.onclick = closeDrawer;
  if (dcall) dcall.onclick = () => { closeDrawer(); pickRetailer(rid); };
  try {
    const b = await api(`/api/retailers/${rid}/brief`);
    $("#drawer-body").innerHTML = briefHTML(b); icons();
    G.fromTo("#drawer-body > *", { y: 12, opacity: 0 }, { y: 0, opacity: 1, duration: .45, stagger: .025, ease: "power3.out", clearProps: "transform,opacity" });
  } catch (err) { $("#drawer-body").innerHTML = `<p class="muted">${esc(err.message)}</p>`; }
}

/* ------------------------------------------------------------------ command palette */
let palItems = [], palSel = 0;
function openPalette(q = "") {
  $("#palette").hidden = false; const inp = $("#palette-input"); inp.value = q; palSel = 0; renderPalette(); inp.focus();
  G.fromTo(".palette-box", { y: -14, scale: .97, opacity: 0 }, { y: 0, scale: 1, opacity: 1, duration: .35, ease: "back.out(1.7)" });
}
function closePalette() { $("#palette").hidden = true; }
function renderPalette() {
  const q = $("#palette-input").value.toLowerCase().trim();
  const pages = [["plan", "Today", "layout-dashboard"], ["call", "Call studio", "audio-lines"], ["records", "Records", "database"], ["dq", "Data quality", "shield-check"]]
    .map(([id, l, i]) => ({ group: "Pages", label: l, icon: i, run: () => { location.hash = id; } }));
  const actions = [
    { group: "Actions", label: "Call the top-priority shop", icon: "phone-outgoing", run: () => $("#call-next").click() },
    { group: "Actions", label: "Toggle light / dark theme", icon: "sun-moon", run: () => $("#theme").click() },
    { group: "Actions", label: "Export orders as CSV", icon: "download", run: () => { location.href = "/api/exports/orders.csv"; } },
  ];
  const shops = S.plan.map(e => ({ group: "Shops", label: e.name, sub: `${e.retailer_id} · ${e.city} · ${e.language}`, e,
    hint: isDNC(e) ? "do-not-call" : e.eligible ? "open in call studio" : (e.blocked_reason || "").toLowerCase(), run: () => pickRetailer(e.retailer_id) }));
  palItems = (q ? [...pages, ...actions, ...shops].filter(i => `${i.label} ${i.sub || ""}`.toLowerCase().includes(q)) : [...pages, ...actions, ...shops.slice(0, 8)]).slice(0, 40);
  palSel = Math.min(palSel, Math.max(0, palItems.length - 1));
  let g = "", h = "";
  palItems.forEach((it, i) => {
    if (it.group !== g) { g = it.group; h += `<div class="p-group">${g}</div>`; }
    h += `<div class="p-item ${i === palSel ? "sel" : ""}" data-i="${i}">${it.e ? avatar(it.e, "sm") : `<span class="p-ic">${ic(it.icon)}</span>`}<span><b>${esc(it.label)}</b>${it.sub ? `<small>${esc(it.sub)}</small>` : ""}</span>${it.hint ? `<span class="p-hint">${esc(it.hint)}</span>` : ""}</div>`;
  });
  $("#palette-list").innerHTML = h || `<div class="empty-list">No results</div>`; icons();
}
$("#palette-input").addEventListener("input", () => { palSel = 0; renderPalette(); });
$("#palette-input").addEventListener("keydown", e => {
  if ((e.key === "ArrowDown" || e.key === "ArrowUp") && palItems.length) {
    e.preventDefault(); palSel = (palSel + (e.key === "ArrowDown" ? 1 : -1) + palItems.length) % palItems.length; renderPalette();
    const sel = $(".p-item.sel"); if (sel) sel.scrollIntoView({ block: "nearest" });
  }
  if (e.key === "Enter" && palItems[palSel]) { const it = palItems[palSel]; closePalette(); it.run(); }
});
$("#palette-list").addEventListener("click", e => { const row = e.target.closest(".p-item"); const it = row && palItems[+row.dataset.i]; if (it) { closePalette(); it.run(); } });
$("#palette").addEventListener("click", e => { if (e.target.id === "palette") closePalette(); });
$("#open-palette").onclick = () => openPalette();
document.addEventListener("keydown", e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("#palette").hidden ? openPalette() : closePalette(); }
  if (e.key === "Escape") { closePalette(); closeDrawer(); }
  if (e.key === "/" && !/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName) && S.page === "call" && !$("#user-input").disabled) { e.preventDefault(); $("#user-input").focus(); }
});

/* ------------------------------------------------------------------ CALL STUDIO */
function pickRetailer(rid) {
  if (S.callId && rid !== S.rid) { toast("A call is in progress", "End the current call before switching shops.", "warn"); location.hash = "call"; return; }
  const changed = rid !== S.rid; S.rid = rid; syncWho();
  if (S.page === "call" || changed) loadBrief();
  if (!S.callId && changed) resetCall();
  location.hash = "call";
}
function syncWho() {
  const e = S.plan.find(x => x.retailer_id === S.rid);
  const av = $("#who-av"), fresh = document.createElement("span");
  fresh.innerHTML = avatar(e || { name: "?" }, "xl" + (S.callId ? " live" : ""));
  const node = fresh.firstElementChild; node.id = "who-av"; av.replaceWith(node);
  $("#who-name").textContent = e ? e.name : "Choose a shop";
  $("#who-sub").innerHTML = e ? `${esc(e.retailer_id)} · ${esc(e.city)} · ${langTag(e.language)}${blockTag(e)}` : "Click to pick from the list";
  $("#start-call").disabled = !e || isDNC(e);
  $("#start-call").title = isDNC(e) ? "This shop is on the do-not-call list" : "";
  setQuick(e?.language);
}
$("#pick-retailer").onclick = () => { if (!S.callId) openPalette(); };

async function loadBrief() {
  const el = $("#tab-brief"), rid = S.rid;
  el.innerHTML = `<p class="sub">Loading brief…</p>`;
  try { const b = await api(`/api/retailers/${rid}/brief`); if (rid !== S.rid) return; el.innerHTML = briefHTML(b); icons(); markCart(); }
  catch (e) { el.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
}
function markCart() { $$("#tab-brief [data-sku]").forEach(el => el.classList.toggle("in", S.cartSkus.has(el.dataset.sku))); }

function moveTabGlider() {
  const b = $("#side-tabs button.on"), g = $(".tab-glider");
  if (!b || !g || !b.offsetWidth) return;
  if (hasGsap) gsap.to(g, { x: b.offsetLeft, width: b.offsetWidth, duration: .4, ease: "power3.out" });
  else g.style.cssText = `transform:translateX(${b.offsetLeft}px);width:${b.offsetWidth}px`;
}
function showSideTab(t) {
  $$("#side-tabs button").forEach(x => x.classList.toggle("on", x.dataset.t === t));
  $("#tab-brief").hidden = t !== "brief"; $("#tab-activity").hidden = t !== "activity";
  moveTabGlider();
  G.fromTo(t === "brief" ? "#tab-brief" : "#tab-activity", { opacity: 0, y: 8 }, { opacity: 1, y: 0, duration: .3, clearProps: "transform,opacity" });
}
$("#side-tabs").addEventListener("click", e => { const b = e.target.closest("button"); if (b) showSideTab(b.dataset.t); });

// Suggested shopkeeper replies, one set per language the shops use (product names stay in English, as spoken).
const SWITCH_EN = ["english", "Can we continue in English please?"], SWITCH_HI = ["hindi", "Hindi mein baat kar sakte ho?"];
const QUICK = {
  Hindi: [["verify", "Haan bolo, main hi maalik hoon"], ["order", "Saffola Gold 5 litre 6 bhej do"], ["boxes", "Parachute 500 ml 10 box chahiye"],
    ["litres", "Saffola Gold 10 litre bhej do"], ["change", "Nahi, Saffola 4 hi kar do"], ["what's new", "Aur kya naya hai?"],
    ["complaint", "Pichhle order mein 2 bottle toot ke aaye the"], SWITCH_EN,
    ["callback", "Abhi busy hoon, kal shaam 5 baje call karna"], ["done", "Bas itna hi"], ["confirm", "Haan sahi hai, confirm karo"],
    ["decline", "Is baar kuch nahi chahiye"], ["discount", "Kuch discount milega kya?"], ["do-not-call", "Mujhe dobara call mat karna"]],
  English: [["verify", "Yes, I'm the owner, go ahead"], ["order", "Send 6 Saffola Gold 5 litre"], ["boxes", "I need 10 boxes of Parachute 500 ml"],
    ["change", "Actually make it 4"], ["complaint", "Last order two bottles were broken"], ["callback", "I'm busy, call me tomorrow at 5 pm"],
    ["done", "That's all"], ["confirm", "Yes, that's correct, confirm it"], ["decline", "Nothing this time"], SWITCH_HI],
  Tamil: [["verify", "ஆமா, நான் தான் ஓனர், சொல்லுங்க"], ["order", "Saffola Gold 5 litre 6 அனுப்புங்க"], ["out of stock", "Parachute 200 ml 5 pieces வேணும்"],
    ["boxes", "Parachute 500 ml 10 box வேணும்"], ["change", "இல்ல, Saffola 4 மட்டும் போதும்"], ["complaint", "போன order-ல 2 bottle உடைஞ்சு வந்துச்சு"],
    ["callback", "இப்போ busy, நாளைக்கு சாயங்காலம் 5 மணிக்கு call பண்ணுங்க"], ["done", "அவ்வளவு தான்"], ["confirm", "சரி, confirm பண்ணுங்க"],
    ["decline", "இந்த தடவை எதுவும் வேண்டாம்"], SWITCH_EN, SWITCH_HI],
  Telugu: [["verify", "అవును, నేనే ఓనర్ ని, చెప్పండి"], ["order", "Saffola Gold 5 litre 6 పంపండి"], ["boxes", "Parachute 500 ml 10 boxes కావాలి"],
    ["change", "లేదు, Saffola 4 మాత్రమే చేయండి"], ["complaint", "పోయిన order లో 2 bottles పగిలిపోయి వచ్చాయి"],
    ["callback", "ఇప్పుడు busy గా ఉన్నాను, రేపు సాయంత్రం 5 గంటలకి call చేయండి"], ["done", "అంతే, ఇంకేమీ వద్దు"], ["confirm", "సరే, confirm చేయండి"],
    ["decline", "ఈసారి ఏమీ వద్దు"], SWITCH_EN, SWITCH_HI],
  Marathi: [["verify", "हो, मीच मालक आहे, बोला"], ["order", "Saffola Gold 5 litre 6 पाठवा"], ["boxes", "Parachute 500 ml चे 10 box हवेत"],
    ["change", "नाही, Saffola 4 च करा"], ["complaint", "मागच्या order मध्ये 2 bottle फुटलेल्या आल्या होत्या"],
    ["callback", "आता busy आहे, उद्या संध्याकाळी 5 वाजता call करा"], ["done", "बस, एवढंच"], ["confirm", "हो, बरोबर आहे, confirm करा"],
    ["decline", "या वेळी काही नको"], SWITCH_HI, SWITCH_EN],
  Gujarati: [["verify", "હા, હું જ માલિક છું, બોલો"], ["order", "Saffola Gold 5 litre 6 મોકલો"], ["boxes", "Parachute 500 ml ના 10 box જોઈએ"],
    ["change", "ના, Saffola 4 જ કરો"], ["complaint", "ગયા order માં 2 bottle તૂટેલી આવી હતી"],
    ["callback", "અત્યારે busy છું, કાલે સાંજે 5 વાગ્યે call કરજો"], ["done", "બસ, આટલું જ"], ["confirm", "હા, બરાબર છે, confirm કરો"],
    ["decline", "આ વખતે કંઈ નથી જોઈતું"], SWITCH_HI, SWITCH_EN],
  Kannada: [["verify", "ಹೌದು, ನಾನೇ ಓನರ್, ಹೇಳಿ"], ["order", "Saffola Gold 5 litre 6 ಕಳುಹಿಸಿ"], ["boxes", "Parachute 500 ml 10 box ಬೇಕು"],
    ["change", "ಇಲ್ಲ, Saffola 4 ಮಾತ್ರ ಮಾಡಿ"], ["complaint", "ಹಿಂದಿನ order ನಲ್ಲಿ 2 bottle ಒಡೆದು ಬಂದಿದ್ದವು"],
    ["callback", "ಈಗ busy ಇದ್ದೀನಿ, ನಾಳೆ ಸಂಜೆ 5 ಗಂಟೆಗೆ call ಮಾಡಿ"], ["done", "ಅಷ್ಟೇ, ಬೇರೆ ಏನೂ ಬೇಡ"], ["confirm", "ಸರಿ, confirm ಮಾಡಿ"],
    ["decline", "ಈ ಸಲ ಏನೂ ಬೇಡ"], SWITCH_EN, SWITCH_HI],
  Malayalam: [["verify", "അതെ, ഞാൻ തന്നെയാണ് ഓണർ, പറഞ്ഞോളൂ"], ["order", "Saffola Gold 5 litre 6 എണ്ണം അയക്കൂ"], ["boxes", "Parachute 500 ml 10 box വേണം"],
    ["change", "അല്ല, Saffola 4 മാത്രം മതി"], ["complaint", "കഴിഞ്ഞ order-ൽ 2 bottle പൊട്ടിയാണ് വന്നത്"],
    ["callback", "ഇപ്പോൾ busy ആണ്, നാളെ വൈകുന്നേരം 5 മണിക്ക് call ചെയ്യൂ"], ["done", "അത്രയേ ഉള്ളൂ"], ["confirm", "ശരി, confirm ചെയ്തോളൂ"],
    ["decline", "ഇത്തവണ ഒന്നും വേണ്ട"], SWITCH_EN, SWITCH_HI],
  Bengali: [["verify", "হ্যাঁ, আমিই মালিক, বলুন"], ["order", "Saffola Gold 5 litre 6টা পাঠান"], ["boxes", "Parachute 500 ml 10 box লাগবে"],
    ["change", "না, Saffola 4টাই করুন"], ["complaint", "আগের order-এ 2টো bottle ভাঙা এসেছিল"],
    ["callback", "এখন busy আছি, কাল সন্ধ্যা 5টায় call করবেন"], ["done", "ব্যস, এইটুকুই"], ["confirm", "হ্যাঁ, ঠিক আছে, confirm করুন"],
    ["decline", "এবার কিছু লাগবে না"], SWITCH_HI, SWITCH_EN],
  Odia: [["verify", "ହଁ, ମୁଁ ହିଁ ମାଲିକ, କୁହନ୍ତୁ"], ["order", "Saffola Gold 5 litre 6ଟା ପଠାନ୍ତୁ"], ["boxes", "Parachute 500 ml 10 box ଦରକାର"],
    ["change", "ନା, Saffola 4ଟା କରନ୍ତୁ"], ["complaint", "ଗତ order ରେ 2ଟା bottle ଭାଙ୍ଗି ଆସିଥିଲା"],
    ["callback", "ଏବେ busy ଅଛି, କାଲି ସନ୍ଧ୍ୟା 5ଟାରେ call କରନ୍ତୁ"], ["done", "ବାସ୍, ଏତିକି"], ["confirm", "ହଁ, ଠିକ୍ ଅଛି, confirm କରନ୍ତୁ"],
    ["decline", "ଏଥର କିଛି ଦରକାର ନାହିଁ"], SWITCH_HI, SWITCH_EN],
  Assamese: [["verify", "হয়, মই মালিক, কওক"], ["order", "Saffola Gold 5 litre 6টা পঠিয়াই দিয়ক"], ["boxes", "Parachute 500 ml 10 box লাগে"],
    ["change", "নহয়, Saffola 4টাহে কৰক"], ["complaint", "যোৱা order-ত 2টা bottle ভগা আহিছিল"],
    ["callback", "এতিয়া busy আছোঁ, কাইলৈ সন্ধিয়া 5 বজাত call কৰিব"], ["done", "বাছ, ইমানেই"], ["confirm", "হয়, ঠিক আছে, confirm কৰক"],
    ["decline", "এইবাৰ একো নালাগে"], SWITCH_HI, SWITCH_EN],
};
const CODE_LANG = { "hi-IN": "Hindi", "en-IN": "English", "ta-IN": "Tamil", "te-IN": "Telugu", "mr-IN": "Marathi", "gu-IN": "Gujarati",
  "kn-IN": "Kannada", "ml-IN": "Malayalam", "bn-IN": "Bengali", "od-IN": "Odia", "as-IN": "Assamese" };
function setQuick(lang) {
  if (!QUICK[lang]) lang = "English";
  S.quickLang = lang;
  $("#quick").innerHTML = QUICK[lang].map(([k, t]) => `<button class="qr" data-text="${esc(t)}" ${S.callId && !S.waiting ? "" : "disabled"}><span>${esc(k)}</span>${esc(t)}</button>`).join("");
  $("#quick").scrollLeft = 0;
}
// Follow the conversation: when the agent replies in another language, suggest replies in that language.
function followQuickLang(code) { const l = CODE_LANG[code]; if (l && l !== S.quickLang) setQuick(l); }
$("#quick").addEventListener("click", e => {
  const c = e.target.closest(".qr"); if (!c || c.disabled) return;
  $("#user-input").value = c.dataset.text;
  if (e.shiftKey) $("#user-input").focus(); else sendText();
});
$("#mode-seg").addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b || b.disabled || S.callId) return;
  S.mode = b.dataset.mode; $$("#mode-seg button").forEach(x => x.classList.toggle("on", x === b)); setInputs();
});

function setStatus(text, cls) { const s = $("#call-status"); s.className = "status " + (cls || ""); s.innerHTML = `<i></i><span>${esc(text)}</span>`; }
function setInputs() {
  const live = !!S.callId;
  $("#user-input").disabled = !live; $("#send").disabled = !live || S.waiting; $("#mic").disabled = !live || S.mode !== "voice" || S.waiting;
  $("#user-input").placeholder = live ? (S.mode === "voice" ? "Hold the mic to speak, or type…" : "Type what the shopkeeper says…  (Enter to send)") : "Start the call to begin";
  $$("#quick .qr").forEach(q => { q.disabled = !live || S.waiting; });
  $("#start-call").hidden = live; $("#end-call").hidden = !live; $("#pick-retailer").disabled = live;
  $$("#mode-seg button").forEach(b => { b.disabled = live || (b.dataset.mode === "voice" && !S.health.voice); });
  $("#nav-live").hidden = !live;
}

Audio16k.onError = msg => toast("Agent audio", msg, "bad", "volume-x");
Audio16k.onState = on => $("#call-status").classList.toggle("speaking", on);
$("#start-call").onclick = async () => {
  if (S.mode === "voice") Audio16k.unlock();
  resetCall(); setStatus("Dialling…", "dial"); $("#start-call").disabled = true;
  try {
    const r = await api("/api/calls", { method: "POST", body: JSON.stringify({ retailer_id: S.rid, mode: S.mode }) });
    S.callId = r.call_id; setStatus("Live", "live"); syncWho(); setInputs();
    S.t0 = Date.now(); S.timer = setInterval(tick, 1000); tick();
    subscribe(); $("#user-input").focus();
    toast("Call connected", `${$("#who-name").textContent} · ${S.mode === "voice" ? "voice" : "text"} mode`, "ok", "phone-call");
  } catch (e) {
    setStatus("Blocked", "bad"); syncWho();
    sysMsg(e.message.includes("DNC") ? "This shop is on the do-not-call list, so the agent won't dial it." : e.message, true);
  }
};
$("#end-call").onclick = async () => { if (S.callId) await api(`/api/calls/${S.callId}/end`, { method: "POST" }).catch(e => toast("Couldn't end the call", e.message, "bad")); };
function tick() { const s = Math.floor((Date.now() - S.t0) / 1000); $("#call-timer").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; }

function resetCall() {
  if (S.es) S.es.close();
  clearInterval(S.timer);
  $("#transcript").innerHTML = `<div class="empty" id="convo-empty"><div class="pulse-ring">${ic("phone-call")}</div><h4>Ready when you are</h4>
    <p>Start the call, then type what the shopkeeper says or tap a suggested reply.<br>The agent answers in the shopkeeper's language and builds the order live.</p></div>`;
  $("#timeline").innerHTML = `<p class="muted center pad">Every action the agent takes (stock checks, adding items, read-back) appears here, with what the rules engine allowed or blocked.</p>`;
  $("#metrics").innerHTML = ""; $("#flags").innerHTML = "";
  $("#outcome").hidden = true; $("#outcome").innerHTML = ""; $("#act-n").hidden = true;
  S.cartSkus = new Set(); S.toolN = 0; S.streamEl = null; S.waiting = false;
  renderCart({ status: "DRAFT", lines: [], total_inr: 0 }); markCart();
  setStatus("Ready", ""); $("#call-timer").textContent = "00:00";
  Audio16k.stopPlayback(); M.state = "idle"; mic.classList.remove("rec");
  icons();
}
function scrollConvo() { const t = $("#transcript"); t.scrollTo({ top: t.scrollHeight, behavior: "smooth" }); }
function addMsg(role, text, meta = []) {
  $("#convo-empty")?.remove();
  const e = S.plan.find(x => x.retailer_id === S.rid);
  const row = document.createElement("div"); row.className = "msg " + role;
  row.innerHTML = (role === "assistant" ? `<span class="avatar sm agent">${ic("sparkles")}</span>` : avatar(e, "sm")) +
    `<div class="bubble">${esc(text)}${meta.length ? `<div class="meta">${meta.map(m => `<span>${esc(m)}</span>`).join("")}</div>` : ""}</div>`;
  $("#transcript").appendChild(row); icons();
  G.fromTo(row, { y: 14, opacity: 0, scale: .97 }, { y: 0, opacity: 1, scale: 1, duration: .45, ease: "back.out(1.6)", clearProps: "transform,opacity" });
  scrollConvo(); return row;
}
function sysMsg(text, bad) {
  $("#convo-empty")?.remove();
  const row = document.createElement("div"); row.className = "msg system" + (bad ? " bad" : "");
  row.innerHTML = `<div class="bubble">${ic(bad ? "alert-octagon" : "info")}<span>${esc(text)}</span></div>`;
  $("#transcript").appendChild(row); icons(); G.fromTo(row, { opacity: 0, y: 8 }, { opacity: 1, y: 0, duration: .3 }); scrollConvo();
}
function setWaiting(on) {
  S.waiting = on; $("#typing")?.remove();
  if (on) {
    const r = document.createElement("div"); r.id = "typing"; r.className = "msg assistant";
    r.innerHTML = `<span class="avatar sm agent">${ic("sparkles")}</span><div class="bubble typing"><i></i><i></i><i></i></div>`;
    $("#transcript").appendChild(r); icons(); G.fromTo(r, { opacity: 0, y: 8 }, { opacity: 1, y: 0, duration: .25 }); scrollConvo();
  }
  setInputs();
}

function subscribe() {
  S.es = new EventSource(`/api/calls/${S.callId}/events`);
  S.es.onmessage = (m) => {
    const ev = JSON.parse(m.data), d = ev.data;
    switch (ev.kind) {
      case "turn":
        if (d.role === "assistant") { $("#typing")?.remove(); if (S.streamEl) { S.streamEl.remove(); S.streamEl = null; }  followQuickLang(d.lang); }
        addMsg(d.role, d.text, [d.lang, d.stt_conf != null ? `heard ${Math.round(d.stt_conf * 100)}%` : null, d.latency_ms ? (d.latency_ms / 1000).toFixed(1) + "s" : null].filter(Boolean));
        if (d.role === "user") setWaiting(true);
        break;
      case "say": {
        if (!S.streamEl) { $("#typing")?.remove(); S.streamEl = addMsg("assistant", ""); $(".bubble", S.streamEl).classList.add("stream"); }
        const b = $(".bubble", S.streamEl); b.textContent = (b.textContent ? b.textContent + " " : "") + d.text; scrollConvo(); break;
      }
      case "tool": renderTool(d); break;
      case "state": renderState(d); break;
      case "audio": Audio16k.enqueue(d.wav_b64); break;
      case "metrics": setWaiting(false); renderMetrics(d); break;
      case "error": setWaiting(false); sysMsg(d.error, true); break;
      case "call_ended": onEnded(d); break;
    }
  };
}
function renderMetrics(d) {
  const u = d.usage || {};
  $("#metrics").innerHTML = [["Reply", (d.turn_latency_ms / 1000).toFixed(1) + "s"], ["First words", d.first_audio_ms != null ? (d.first_audio_ms / 1000).toFixed(1) + "s" : "–"],
    ["Steps", d.rounds], ["Tokens", `${((u.input_tokens || 0) + (u.cache_read_input_tokens || 0)).toLocaleString("en-IN")} in · ${(u.output_tokens || 0).toLocaleString("en-IN")} out`]]
    .map(([k, v]) => `<span class="metric">${k} <b>${esc(v)}</b></span>`).join("");
}

const TOOL_INFO = {
  verify_identity: ["user-check", "Checked who is on the line"], get_retailer_brief: ["notebook-text", "Looked up the shop's history"], search_products: ["search", "Searched the catalogue"],
  get_product_info: ["package", "Checked price and stock"], add_item: ["plus", "Added to the order"], update_item: ["pencil", "Changed a quantity"], remove_item: ["minus", "Removed an item"],
  record_offer: ["message-circle", "Logged a suggestion"], read_back: ["repeat", "Read the order back"], confirm_order: ["badge-check", "Confirmed the order"], schedule_callback: ["alarm-clock", "Booked a callback"],
  log_complaint: ["file-warning", "Logged a complaint"], escalate_to_human: ["user-round-cog", "Handed over to a person"], set_dnc: ["ban", "Marked do-not-call"], log_market_insight: ["lightbulb", "Noted market feedback"], end_call: ["phone-off", "Ended the call"],
};
const TOOL_TOASTS = { confirm_order: ["Order confirmed", "ok"], log_complaint: ["Complaint logged", "warn"], schedule_callback: ["Callback booked", "ok"], escalate_to_human: ["Handed to a person", "warn"], set_dnc: ["Marked do-not-call", "warn"] };
function toolSummary(d) {
  const i = d.input || {}, r = d.result || {};
  if (!d.ok) return `${d.error_code}${r.hint ? " · " + r.hint : ""}`;
  switch (d.tool) {
    case "add_item": case "update_item": return `${i.sku_id} × ${i.quantity} ${i.unit || ""}`.trim();
    case "search_products": return `"${i.query || ""}" → ${r.status || ""}${r.candidates?.[0] ? " · " + r.candidates[0].product : ""}`;
    case "schedule_callback": return i.requested_text || i.iso_datetime || "";
    case "log_complaint": return [r.ticket_no, i.category].filter(Boolean).join(" · ");
    case "end_call": return i.outcome || "";
    case "verify_identity": return i.speaker_role || "";
    case "read_back": return r.total_inr != null ? `total ${inr(r.total_inr)}` : "";
    case "confirm_order": return r.order_id || "";
    default: return "";
  }
}
function renderTool(d) {
  if (!S.toolN) $("#timeline").innerHTML = "";
  S.toolN++; $("#act-n").hidden = false; $("#act-n").textContent = S.toolN;
  G.fromTo("#act-n", { scale: 1.5 }, { scale: 1, duration: .4, ease: "back.out(3)" });
  const [icon, label] = TOOL_INFO[d.tool] || ["cog", d.tool];
  const el = document.createElement("div"); el.className = "tl" + (d.ok ? "" : " bad");
  el.innerHTML = `<span class="tl-ic">${ic(d.ok ? icon : "shield-alert")}</span><div>
    <div class="tl-name">${esc(label)} ${d.ok ? "" : `<span class="tag bad">blocked by rules</span>`}<small>${d.latency_ms} ms</small></div>
    <div class="tl-desc">${esc(toolSummary(d))}</div>
    <details><summary>${esc(d.tool)} · details</summary><pre>${esc(JSON.stringify({ input: d.input, result: d.result }, null, 2))}</pre></details></div>`;
  $("#timeline").appendChild(el); icons();
  G.fromTo(el, { x: -12, opacity: 0 }, { x: 0, opacity: 1, duration: .4, ease: "power3.out", clearProps: "transform,opacity" });
  $("#tab-activity").scrollTop = 1e9;
  if (d.ok && TOOL_TOASTS[d.tool]) toast(TOOL_TOASTS[d.tool][0], toolSummary(d), TOOL_TOASTS[d.tool][1]);
  if (!d.ok && d.error_code === "OUT_OF_STOCK") toast("Out of stock", "The rules engine blocked it; the agent offers an alternative.", "warn");
  if (!d.ok && d.error_code === "STOCK_LIMIT") toast("Stock limit", "Only the available quantity can be ordered.", "warn");
}

function renderStepper(status) {
  const order = ["DRAFT", "READ_BACK", "CONFIRMED", "SUBMITTED"], idx = order.indexOf(status);
  const was = $("#stepper li.cur")?.dataset.s;
  $("#stepper").classList.toggle("abandoned", status === "ABANDONED");
  const final = status === "SUBMITTED";  // last step: everything is done
  $$("#stepper li").forEach((li, i) => { li.classList.toggle("done", idx >= 0 && (i < idx || final)); li.classList.toggle("cur", !final && (i === idx || (status === "ABANDONED" && i === 0))); });
  const cur = $("#stepper li.cur i"); if (cur && was !== status) G.fromTo(cur, { scale: .6 }, { scale: 1, duration: .5, ease: "back.out(3)" });
}
const STATE_LABEL = { DRAFT: "Draft", READ_BACK: "Read back", CONFIRMED: "Confirmed", SUBMITTED: "Sent to distributor", ABANDONED: "Abandoned" };
function renderCart(c) {
  const box = $("#cart");
  const flip = hasGsap && window.Flip && $$("#cart .line").length ? Flip.getState("#cart .line") : null;
  const prev = new Map($$("#cart .line").map(l => [l.dataset.sku, l.dataset.qty]));
  box.innerHTML = c.lines.length ? c.lines.map(l => `<div class="line" data-sku="${l.sku_id}" data-qty="${l.qty}" data-flip-id="${l.sku_id}">
      <span class="qty">${l.qty}</span><div><div class="l-name">${esc(l.product)}</div><div class="l-sub">${l.qty} ${esc(l.unit)} × ${inr(l.unit_price_inr)} · ${esc(l.source)}</div></div><span class="l-val">${inr(l.line_value_inr)}</span></div>`).join("")
    : `<div class="empty-cart">${ic("shopping-basket")}<span>Items appear here as the shopkeeper orders.</span></div>`;
  icons();
  if (flip) Flip.from(flip, { duration: .5, ease: "power3.out" });
  $$("#cart .line").forEach(l => {
    if (!prev.has(l.dataset.sku)) G.fromTo(l, { opacity: 0, x: -24 }, { opacity: 1, x: 0, duration: .55, ease: "power3.out", clearProps: "transform,opacity" });
    else if (prev.get(l.dataset.sku) !== l.dataset.qty) G.fromTo($(".qty", l), { scale: 1.4 }, { scale: 1, duration: .8, ease: "elastic.out(1,.45)" });
  });
  countUp($("#cart-total"), c.total_inr, { prefix: "₹", dur: .8 });
  $("#order-state").textContent = (STATE_LABEL[c.status] || c.status) + (c.readback_version ? ` · v${c.readback_version}` : "");
  $("#order-state").className = "state-chip " + c.status;
  $("#order-sub").textContent = c.lines.length ? `${c.lines.length} line${c.lines.length > 1 ? "s" : ""} · ${c.lines.reduce((s, l) => s + l.qty, 0)} units` : "Builds as the shopkeeper speaks";
  renderStepper(c.status);
}
function renderState(s) {
  renderCart(s.cart);
  S.cartSkus = new Set(s.cart.lines.map(l => l.sku_id)); markCart();
  const f = s.flags || {}, labels = { verified: ["user-check", "Owner verified", "ok"], wrong_person: ["user-x", "Wrong person", "warn"], complaint_logged: ["file-warning", "Complaint logged", "warn"],
    escalated: ["user-round-cog", "Escalated", "warn"], callback_created: ["alarm-clock", "Callback booked", "info"], dnc_set: ["ban", "Do-not-call", "bad"], declined_order: ["hand", "Declined", "warn"] };
  $("#flags").innerHTML = Object.entries(labels).filter(([k]) => f[k] === true).map(([, [i, l, c]]) => `<span class="tag ${c}">${ic(i)}${l}</span>`).join("");
  icons();
}

const OUTCOME = {
  ORDER_CONFIRMED: ["party-popper", "ok", "Order placed", "Sent to the distributor's system"], CALLBACK_SCHEDULED: ["alarm-clock", "ok", "Callback booked", "The agent will call back at the agreed time"],
  NO_ORDER_STOCKED_UP: ["package-check", "warn", "No order today", "The shop is stocked up"], NO_ORDER_DECLINED: ["hand", "warn", "Shopkeeper declined", "Accepted politely, no pressure"],
  ESCALATED: ["user-round-cog", "warn", "Handed to a person", "A sales representative will follow up"], COMPLAINT_LOGGED: ["file-warning", "warn", "Complaint logged", "Ticket raised for the distributor team"],
  WRONG_PERSON: ["user-x", "warn", "Wrong person", "No shop data was shared"], DNC_REQUESTED: ["ban", "bad", "Do-not-call set", "This shop will never be dialled again"],
  TECH_FAILURE: ["wifi-off", "bad", "Technical problem", "The agent apologised and booked a callback"],
  ENDED_BY_OPERATOR: ["phone-off", "", "Ended from the console", "The call was stopped with the End call button"],
};
async function onEnded(d) {
  setWaiting(false); clearInterval(S.timer);
  const id = S.callId; S.callId = null; if (S.es) S.es.close();
  setStatus("Ended", "ended"); syncWho(); setInputs();
  const [icon, cls, title, sub] = OUTCOME[d.outcome] || ["phone-off", "", "Call ended", d.outcome || ""];
  const out = $("#outcome"); out.className = "outcome " + cls; out.hidden = false;
  out.innerHTML = `<span class="outcome-ic">${ic(icon)}</span><div class="outcome-text"><b>${esc(title)}</b><small>${esc(sub)}</small>${d.order_id ? `<small class="mono">${esc(d.order_id)}</small>` : ""}</div>
    <div class="outcome-actions">${d.order_id ? `<button class="btn ghost sm" id="view-order">${ic("braces")}Order JSON</button>` : ""}<button class="btn ghost sm" id="view-transcript">${ic("scroll-text")}Transcript</button></div>`;
  icons();
  G.fromTo(out, { y: 16, opacity: 0, scale: .97 }, { y: 0, opacity: 1, scale: 1, duration: .6, ease: "back.out(1.7)", clearProps: "transform,opacity" });
  $("#view-transcript").onclick = () => openTranscript(id);
  if (d.order_id) $("#view-order").onclick = async () => {
    try { const o = await api(`/api/orders/${d.order_id}`); openDrawer(`<div class="d-title"><span class="avatar xl agent">${ic("braces")}</span><div><b>${esc(d.order_id)}</b><small>Payload sent to the distributor system</small></div></div>`, `<pre style="max-height:none">${esc(JSON.stringify(o, null, 2))}</pre>`); }
    catch (e) { toast("Order file not found", e.message, "bad"); }
  };
  if (d.outcome === "ORDER_CONFIRMED") confetti();
  toast("Call ended", title, cls || "info", icon);
}

async function sendText() {
  const inp = $("#user-input"), text = inp.value.trim();
  if (!text || !S.callId || S.waiting) return;
  inp.value = "";
  const conf = $("#conf-on").checked ? Number($("#conf").value) : null, lang = $("#lang-override").value || null;
  S.waiting = true; setInputs();
  try { await api(`/api/calls/${S.callId}/text-turn`, { method: "POST", body: JSON.stringify({ text, stt_conf: conf, lang }) }); }
  catch (e) { setWaiting(false); sysMsg(e.message, true); }
  finally { if (S.callId) { S.waiting = !!$("#typing"); setInputs(); inp.focus(); } }
}
$("#send").onclick = sendText;
$("#user-input").addEventListener("keydown", e => { if (e.key === "Enter") sendText(); });
$("#conf").oninput = () => { $("#conf-on").checked = true; $("#conf-val").textContent = Math.round($("#conf").value * 100) + "%"; };

// Push-to-talk: hold to speak and release to send, or tap once to start and tap again to send.
const mic = $("#mic");
const M = { state: "idle", downAt: 0, upEarly: false };  // idle | starting | rec | latched | sending
async function micDown(e) {
  e.preventDefault(); if (mic.disabled) return;
  if (M.state === "latched") return micSend();
  if (M.state !== "idle") return;
  M.state = "starting"; M.downAt = performance.now(); M.upEarly = false;
  try { mic.setPointerCapture(e.pointerId); } catch (_) {}
  try {
    Audio16k.stopPlayback(); Audio16k.unlock(); await Audio16k.start();
    M.state = "rec"; mic.classList.add("rec");
    if (M.upEarly) latch();  // released while the mic was still opening (e.g. permission prompt): treat as a tap
  } catch (err) { M.state = "idle"; toast("Microphone unavailable", err.name === "NotAllowedError" ? "Allow microphone access for localhost in the address bar" : err.message, "bad", "mic-off"); }
}
function latch() { M.state = "latched"; toast("Listening…", "Speak now, then tap the mic again to send", "", "mic"); }
function micUp(e) {
  e.preventDefault();
  if (M.state === "starting") { M.upEarly = true; return; }
  if (M.state !== "rec") return;
  if (performance.now() - M.downAt < 400) return latch();  // quick tap: keep listening
  micSend();
}
async function micSend() {
  M.state = "sending"; mic.classList.remove("rec");
  const rec = await Audio16k.stop();
  M.state = "idle";
  if (rec.seconds < 0.5) return toast("Too short", "Hold the mic while you speak (or tap, speak, tap again)", "bad", "mic");
  if (rec.peak < 0.01) return toast("No sound picked up", "Check the browser's microphone and input level", "bad", "mic-off");
  const fd = new FormData(); fd.append("audio", rec.blob, "turn.wav"); fd.append("lang_hint", $("#lang-override").value || "");
  setWaiting(true);
  try {
    const r = await fetch(`/api/calls/${S.callId}/voice-turn`, { method: "POST", body: fd });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { setWaiting(false); sysMsg(j.detail || `Voice turn failed (${r.status})`, true); }
    else if (j.empty) { setWaiting(false); toast("Didn't catch that", "Nothing was recognised. Try again a little closer to the mic", "bad", "mic"); }
  } catch (err) { setWaiting(false); sysMsg(err.message, true); }
}
mic.addEventListener("pointerdown", micDown); mic.addEventListener("pointerup", micUp); mic.addEventListener("pointercancel", micUp);

/* ------------------------------------------------------------------ RECORDS */
const KINDS = [["orders", "Orders", "receipt"], ["order_lines", "Order lines", "list"], ["callbacks", "Callbacks", "alarm-clock"], ["complaints", "Complaints", "file-warning"],
  ["escalations", "Escalations", "user-round-cog"], ["lost_demand", "Lost sales", "trending-down"], ["insights", "Market insights", "lightbulb"], ["dnc", "Do-not-call", "ban"],
  ["offers", "Offers", "message-circle"], ["review_flags", "Review flags", "flag"]];
function cell(c, v) {
  if (v == null || v === "") return `<td class="muted">–</td>`;
  const s = String(v);
  if (/status|outcome|severity|reason$/.test(c)) {
    const k = /SUBMITTED|CONFIRMED|sent|delivered|ok|done|SCHEDULED/i.test(s) ? "ok" : /fail|ABANDON|error|DNC|TECH/i.test(s) ? "bad" : /pending|open|warn|oos|limit|ESCAL|COMPLAINT/i.test(s) ? "warn" : "";
    return `<td><span class="tag ${k}">${esc(s)}</span></td>`;
  }
  if (/_inr$|^total|value/.test(c) && !isNaN(v)) return `<td class="num">${inr(v)}</td>`;
  if (/(^|_)id$|_ref$|^ticket/.test(c)) return `<td class="id" title="${esc(s)}">${esc(s)}</td>`;
  if (typeof v === "number") return `<td class="num">${v}</td>`;
  return `<td title="${esc(s)}">${esc(s)}</td>`;
}
function table(rows, clickable) {
  if (!rows.length) return `<div class="t-empty">${ic("inbox")}Nothing here yet. Make a call to create records.</div>`;
  const cols = Object.keys(rows[0]);
  return `<table><thead><tr>${cols.map(c => `<th>${esc(c.replace(/_/g, " "))}</th>`).join("")}</tr></thead><tbody>${rows.map(r =>
    `<tr${clickable ? ` class="click" data-call="${esc(r.call_id)}"` : ""}>${cols.map(c => cell(c, r[c])).join("")}</tr>`).join("")}</tbody></table>`;
}
async function loadRecords() {
  const counts = await Promise.all(KINDS.map(([k]) => api(`/api/records/${k}`).then(r => r.length).catch(() => 0)));
  $("#kinds").innerHTML = KINDS.map(([k, l, i], n) => `<button class="kind ${k === S.rec.kind ? "on" : ""}" data-k="${k}">${ic(i)}${l}<span class="pill">${counts[n]}</span></button>`).join("");
  icons();
  await loadRecordKind();
  const calls = await api("/api/calls");
  $("#calls").innerHTML = table(calls.map(c => ({ call_id: c.call_id, retailer_id: c.retailer_id, mode: c.mode, started_at: (c.started_at || "").replace("T", " ").slice(0, 19), outcome: c.outcome, summary: c.summary, input_tokens: c.input_tokens, output_tokens: c.output_tokens })), true);
  icons();
}
async function loadRecordKind() {
  S.rec.rows = await api(`/api/records/${S.rec.kind}`);
  $("#rec-title").textContent = KINDS.find(k => k[0] === S.rec.kind)[1];
  renderRecords(true);
}
function renderRecords(animate) {
  const q = $("#rec-search").value.toLowerCase();
  const rows = q ? S.rec.rows.filter(r => JSON.stringify(r).toLowerCase().includes(q)) : S.rec.rows;
  $("#rec-sub").textContent = `${rows.length} row${rows.length === 1 ? "" : "s"}`;
  $("#records").innerHTML = table(rows); icons();
  if (animate) G.fromTo("#records tbody tr", { opacity: 0, y: 6 }, { opacity: 1, y: 0, duration: .35, stagger: .015, clearProps: "transform,opacity" });
}
$("#kinds").addEventListener("click", e => { const b = e.target.closest(".kind"); if (!b) return; S.rec.kind = b.dataset.k; $$("#kinds .kind").forEach(x => x.classList.toggle("on", x === b)); loadRecordKind(); });
$("#rec-search").addEventListener("input", () => renderRecords(false));
$("#refresh-records").onclick = () => { loadRecords(); toast("Records refreshed", "", "info", "refresh-cw"); };
$("#calls").addEventListener("click", e => { const tr = e.target.closest("tr[data-call]"); if (tr) openTranscript(tr.dataset.call); });
async function openTranscript(callId) {
  try {
    const t = await api(`/api/calls/${callId}/transcript`);
    const body = `<div class="transcript" style="padding:0;overflow:visible">` + t.turns.map(x => `<div class="msg ${x.role}">${x.role === "assistant" ? `<span class="avatar sm agent">${ic("sparkles")}</span>` : `<span class="avatar sm" style="--h:30">R</span>`}<div class="bubble">${esc(x.text)}<div class="meta"><span>${esc(x.lang || "")}</span></div></div></div>`).join("") + `</div>`
      + `<div class="sec">${ic("activity")}Agent actions (${t.tools.length})</div>` + t.tools.map(x => `<div class="other"><span class="row">${ic((TOOL_INFO[x.tool] || ["cog"])[0])}<b>${esc((TOOL_INFO[x.tool] || [0, x.tool])[1])}</b></span>${x.ok ? `<span class="tag ok">ok</span>` : `<span class="tag bad">${esc(x.error_code || "blocked")}</span>`}</div>`).join("");
    openDrawer(`<div class="d-title"><span class="avatar xl agent">${ic("scroll-text")}</span><div><b>Call transcript</b><small>${esc(callId)}</small></div></div>`, body);
  } catch (e) { toast("Couldn't load transcript", e.message, "bad"); }
}

/* ------------------------------------------------------------------ DATA QUALITY */
let dqRows = [];
async function loadDQ() {
  dqRows = await api("/api/data-quality");
  const by = s => dqRows.filter(r => r.severity === s).length;
  $("#dq-kpis").innerHTML = [["scan-search", "Findings", dqRows.length, "#8DB9F0"], ["alert-triangle", "Warnings", by("warning"), "#fbbf24"], ["x-octagon", "Errors", by("error"), "#fb7185"], ["info", "Info", by("info"), "#B7B2EC"]]
    .map(([i, l, v, c]) => `<div class="kpi" style="--kc:${c}"><div class="kpi-top"><span class="kpi-ic">${ic(i)}</span></div><div class="kpi-label">${l}</div><div class="kpi-val" data-to="${v}">0</div></div>`).join("");
  $$("#dq-kpis .kpi-val").forEach(e => countUp(e, +e.dataset.to));
  G.fromTo("#dq-kpis .kpi", { y: 16, opacity: 0 }, { y: 0, opacity: 1, stagger: .06, duration: .5, clearProps: "transform,opacity" });
  const sevs = [...new Set(dqRows.map(r => r.severity))];
  $("#dq-filter").innerHTML = `<button class="chip ${S.dqFilter ? "" : "on"}" data-s="">All <span class="n">${dqRows.length}</span></button>` + sevs.map(s => `<button class="chip ${S.dqFilter === s ? "on" : ""}" data-s="${esc(s)}">${esc(s)} <span class="n">${by(s)}</span></button>`).join("");
  renderDQ(); icons();
}
function renderDQ() {
  const rows = S.dqFilter ? dqRows.filter(r => r.severity === S.dqFilter) : dqRows;
  $("#dq").innerHTML = rows.map(r => `<div class="dq ${esc(r.severity)}"><div class="dq-top"><span class="dq-name">${esc(r.check_name.replace(/_/g, " "))}</span><span class="tag ${r.severity === "warning" ? "warn" : r.severity === "error" ? "bad" : "info"}">${esc(r.severity)}</span></div><p>${esc(r.detail)}</p></div>`).join("");
  G.fromTo("#dq .dq", { y: 14, opacity: 0 }, { y: 0, opacity: 1, duration: .45, stagger: .03, ease: "power3.out", clearProps: "transform,opacity" });
}
$("#dq-filter").addEventListener("click", e => { const b = e.target.closest(".chip"); if (!b) return; S.dqFilter = b.dataset.s; $$("#dq-filter .chip").forEach(x => x.classList.toggle("on", x === b)); renderDQ(); });

/* ------------------------------------------------------------------ ambient motion */
function ambient() {
  if (!hasGsap || reduced) return;
  gsap.to(".orbit span", { scale: 1.08, duration: 2.4, repeat: -1, yoyo: true, ease: "sine.inOut", stagger: .4 });
  gsap.to(".hero-phone", { y: -8, rotation: -4, duration: 2.2, repeat: -1, yoyo: true, ease: "sine.inOut" });
  gsap.to(".aurora i", { x: (i) => [60, -80, 40][i], y: (i) => [40, 60, -50][i], duration: 14, repeat: -1, yoyo: true, ease: "sine.inOut", stagger: 2 });
}

/* ------------------------------------------------------------------ boot */
(async function boot() {
  icons();
  resetCall(); setInputs();
  await loadHealth(); setInputs();
  route();
  try { await loadPlan(); } catch (e) { toast("Couldn't load the plan", e.message, "bad"); }
  syncWho();
  ambient(); moveGlider();
})();
