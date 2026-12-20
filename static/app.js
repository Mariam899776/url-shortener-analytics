"use strict";
const $ = (s, r = document) => r.querySelector(s);
const app = $("#app");
const LS = "trimly.links";
const store = {
  all() { try { return JSON.parse(localStorage.getItem(LS)) || []; } catch { return []; } },
  add(l) { const a = this.all().filter(x => x.code !== l.code); a.unshift(l); localStorage.setItem(LS, JSON.stringify(a.slice(0, 200))); },
  remove(code) { localStorage.setItem(LS, JSON.stringify(this.all().filter(x => x.code !== code))); },
};
let timer = null;

function h(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null) e.append(c.nodeType ? c : document.createTextNode(c));
  return e;
}
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(t._t); t._t = setTimeout(() => t.classList.remove("show"), 1800); }
async function copy(text) { try { await navigator.clipboard.writeText(text); toast("Copied!"); } catch { toast("Press Ctrl+C to copy"); } }
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong");
  return data;
}
const fmt = n => new Intl.NumberFormat().format(n);
const host = u => { try { return new URL(u).host; } catch { return u; } };

/* ---------- Home ---------- */
function home() {
  const err = h("p", { class: "err" });
  const result = h("div");
  const url = h("input", { type: "text", placeholder: "Paste a long link, e.g. https://example.com/very/long/page", "aria-label": "Long URL", autofocus: true, autocomplete: "off" });
  const alias = h("input", { type: "text", placeholder: "my-link (optional)", maxlength: 32, "aria-label": "Custom alias" });
  const exp = h("select", { "aria-label": "Expiry" }, h("option", { value: "" }, "Never"), h("option", { value: 1 }, "1 day"), h("option", { value: 7 }, "7 days"), h("option", { value: 30 }, "30 days"));
  const max = h("input", { type: "number", min: 1, placeholder: "Unlimited", "aria-label": "Max clicks" });
  const btn = h("button", { class: "btn", type: "submit" }, "Shorten");
  const form = h("form", { class: "card form", onsubmit: async e => {
    e.preventDefault(); err.textContent = ""; btn.disabled = true; btn.textContent = "Shortening…";
    try {
      const body = { url: url.value };
      if (alias.value.trim()) body.alias = alias.value.trim();
      if (exp.value) body.expires_in_days = +exp.value;
      if (max.value) body.max_clicks = +max.value;
      const d = await api("/api/links", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
      store.add({ code: d.code, token: d.manage_token, url: d.url, short_url: d.short_url, created: Date.now() });
      result.replaceChildren(h("div", { class: "result" },
        h("div", { class: "short" }, d.short_url), h("div", { class: "orig" }, "→ " + d.url),
        h("div", { class: "acts" },
          h("button", { class: "btn sm", type: "button", onclick: () => copy(d.short_url) }, "Copy link"),
          h("a", { class: "btn sm ghost", href: `#/s/${d.code}`, style: "text-decoration:none;display:inline-block" }, "View analytics"))));
      url.value = ""; alias.value = "";
    } catch (ex) { err.textContent = ex.message; }
    btn.disabled = false; btn.textContent = "Shorten";
  } },
    h("div", { class: "row" }, url, btn),
    h("details", {}, h("summary", {}, "Options"),
      h("div", { class: "opts" }, h("div", {}, h("label", {}, "Custom alias"), alias), h("div", {}, h("label", {}, "Expires after"), exp), h("div", {}, h("label", {}, "Max clicks"), max))),
    err, result);
  const feat = (i, t, d) => h("div", { class: "card feat" }, h("i", {}, i), h("b", {}, t), h("span", {}, d));
  const mine = store.all().slice(0, 4);
  app.replaceChildren(
    h("h1", {}, "Short links. ", h("em", {}, "Real insight.")),
    h("p", { class: "sub" }, "Shorten any URL, then watch the clicks roll in: where visitors come from, what device they use, and when they show up."),
    form,
    mine.length ? h("div", {}, h("div", { class: "sec-h" }, h("h2", {}, "Recent links"), h("a", { href: "#/links", class: "pill" }, "See all")), linkList(mine)) : "",
    h("div", { class: "features" },
      feat("📈", "Live analytics", "Clicks per day, unique visitors, referrers, browsers and devices."),
      feat("🛡️", "Abuse protection", "Blocks private addresses and bad schemes, rate limits creators, auto-disables reported links."),
      feat("⏳", "Expiry & limits", "Links can expire or stop after a set number of clicks, even under heavy traffic."),
      feat("🔒", "Private by design", "No accounts. Only you hold the manage key. Visitor IPs are never stored.")));
}

function linkList(items) {
  return h("div", { class: "list" }, items.map(l => h("a", { class: "item", href: `#/s/${l.code}` },
    h("div", { class: "t" }, h("b", {}, l.short_url.replace(/^https?:\/\//, "")), h("span", {}, l.url)),
    h("span", { class: "pill" }, "Analytics →"))));
}

function myLinks() {
  const items = store.all();
  app.replaceChildren(h("div", { class: "sec-h" }, h("h2", {}, "My links"), h("a", { href: "#/", class: "btn sm" }, "+ New")),
    items.length ? linkList(items) : h("div", { class: "card empty" }, "No links yet. Links you create in this browser show up here."));
}

/* ---------- Stats ---------- */
function barList(title, rows) {
  return h("div", { class: "card panel" }, h("h3", {}, title),
    rows.length ? rows.map(r => h("div", { class: "bar" },
      h("div", { class: "l" }, h("span", {}, r.label), h("span", {}, `${fmt(r.count)} · ${r.pct}%`)),
      h("div", { class: "tr" }, h("div", { class: "fi", style: `width:${r.pct}%` })))) : h("div", { class: "none" }, "No data yet"));
}

function chart(series) {
  const W = 800, H = 240, P = { l: 36, r: 10, t: 12, b: 26 };
  const max = Math.max(4, ...series.map(s => s.clicks));
  const niceMax = Math.ceil(max / 4) * 4;
  const x = i => P.l + (i * (W - P.l - P.r)) / (series.length - 1);
  const y = v => P.t + (1 - v / niceMax) * (H - P.t - P.b);
  const ns = "http://www.w3.org/2000/svg";
  const el = (t, a = {}) => { const e = document.createElementNS(ns, t); for (const k in a) e.setAttribute(k, a[k]); return e; };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "ch", role: "img", "aria-label": "Clicks per day, last 30 days" });
  const defs = el("defs"); const g = el("linearGradient", { id: "gr", x1: 0, y1: 0, x2: 0, y2: 1 });
  g.append(el("stop", { offset: "0%", "stop-color": "#6c7bff", "stop-opacity": ".45" }), el("stop", { offset: "100%", "stop-color": "#6c7bff", "stop-opacity": "0" }));
  defs.append(g); svg.append(defs);
  for (let i = 0; i <= 4; i++) {
    const v = (niceMax / 4) * i;
    svg.append(el("line", { x1: P.l, x2: W - P.r, y1: y(v), y2: y(v), stroke: "#262b49", "stroke-width": 1 }));
    const t = el("text", { x: P.l - 8, y: y(v) + 4, fill: "#8f96ba", "font-size": 11, "text-anchor": "end" }); t.textContent = Math.round(v); svg.append(t);
  }
  [0, 7, 14, 21, series.length - 1].forEach(i => { const t = el("text", { x: x(i), y: H - 6, fill: "#8f96ba", "font-size": 11, "text-anchor": i === 0 ? "start" : i === series.length - 1 ? "end" : "middle" }); t.textContent = series[i].date.slice(5); svg.append(t); });
  const pts = series.map((s, i) => `${x(i)},${y(s.clicks)}`);
  svg.append(el("path", { d: `M${x(0)},${y(0)} L${pts.join(" L")} L${x(series.length - 1)},${y(0)} Z`, fill: "url(#gr)" }));
  svg.append(el("polyline", { points: pts.join(" "), fill: "none", stroke: "#8b9bff", "stroke-width": 2.5, "stroke-linejoin": "round", "stroke-linecap": "round" }));
  const dot = el("circle", { r: 5, fill: "#22d3ee", stroke: "#0b0d17", "stroke-width": 2, opacity: 0 }); svg.append(dot);
  const tip = h("div", { class: "tip" });
  const wrap = h("div", { class: "card chart" }, h("h3", {}, "Clicks, last 30 days"), svg, tip);
  svg.addEventListener("mousemove", e => {
    const r = svg.getBoundingClientRect(); const px = ((e.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(series.length - 1, Math.round(((px - P.l) / (W - P.l - P.r)) * (series.length - 1))));
    dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(series[i].clicks)); dot.setAttribute("opacity", 1);
    tip.textContent = `${series[i].date}: ${series[i].clicks} click${series[i].clicks === 1 ? "" : "s"}`;
    tip.style.left = `${(x(i) / W) * r.width + svg.offsetLeft}px`; tip.style.top = `${(y(series[i].clicks) / H) * r.height + svg.offsetTop}px`; tip.style.opacity = 1;
  });
  svg.addEventListener("mouseleave", () => { dot.setAttribute("opacity", 0); tip.style.opacity = 0; });
  return wrap;
}

async function stats(code, tokenFromUrl) {
  const saved = store.all().find(l => l.code === code);
  const token = tokenFromUrl || (saved && saved.token);
  if (!token) { app.replaceChildren(h("div", { class: "card empty" }, "You need the manage key for this link to view its analytics. Open the link from the browser that created it.")); return; }
  const render = async first => {
    let d;
    try { d = await api(`/api/links/${encodeURIComponent(code)}/stats`, { headers: { "x-manage-token": token } }); }
    catch (ex) { if (first) app.replaceChildren(h("div", { class: "card empty" }, ex.message, h("br"), h("a", { href: "#/links" }, "Back to my links"))); return; }
    if (tokenFromUrl && !saved) store.add({ code, token, url: d.url, short_url: d.short_url, created: Date.now() });
    const kpi = (l, v) => h("div", { class: "card kpi" }, h("small", {}, l), h("div", {}, fmt(v)));
    const del = h("button", { class: "btn sm danger", onclick: async () => {
      if (!confirm("Delete this link and all its analytics? The short URL will stop working.")) return;
      try { await api(`/api/links/${encodeURIComponent(code)}`, { method: "DELETE", headers: { "x-manage-token": token } }); store.remove(code); toast("Link deleted"); location.hash = "#/links"; } catch (ex) { toast(ex.message); }
    } }, "Delete link");
    const notes = [];
    if (d.expires_at) notes.push("Expires " + new Date(d.expires_at).toLocaleString());
    if (d.max_clicks) notes.push(`Limit: ${fmt(d.max_clicks)} clicks`);
    if (d.bot_clicks) notes.push(`${fmt(d.bot_clicks)} bot click${d.bot_clicks > 1 ? "s" : ""} excluded from charts`);
    app.replaceChildren(
      h("div", { class: "head" },
        h("div", {}, h("h2", {}, d.short_url.replace(/^https?:\/\//, ""), d.disabled ? h("span", { class: "badge" }, "disabled") : ""), h("p", {}, "→ " + d.url)),
        h("div", { class: "acts" }, h("button", { class: "btn sm", onclick: () => copy(d.short_url) }, "Copy link"), h("a", { class: "btn sm ghost", href: d.short_url, target: "_blank", rel: "noopener", style: "text-decoration:none" }, "Open"))),
      h("div", { class: "kpis" }, kpi("Total clicks", d.total_clicks), kpi("Unique visitors", d.unique_visitors), kpi("Last 24 hours", d.last_24h)),
      chart(d.series),
      h("div", { class: "grid4" }, barList("Top referrers", d.referrers), barList("Browsers", d.browsers), barList("Operating systems", d.os), barList("Devices", d.devices)),
      h("div", { class: "manage" }, notes.join(" · "), h("span", { style: "flex:1" }), h("button", { class: "btn sm ghost", onclick: () => copy(`${location.origin}/#/s/${code}/${token}`) }, "Copy private analytics link"), del));
  };
  await render(true);
  timer = setInterval(() => render(false), 10000);
}


/* ---------- Admin ---------- */
const adminTok = { get: () => sessionStorage.getItem("trimly.admin"), set: t => sessionStorage.setItem("trimly.admin", t), clear: () => sessionStorage.removeItem("trimly.admin") };
const adminApi = (path, opts = {}) => api("/api/admin" + path, { ...opts, headers: { ...(opts.headers || {}), authorization: "Bearer " + adminTok.get() } });

async function adminPage() {
  if (adminTok.get()) {
    try { await adminDashboard(""); return; } catch (e) { adminTok.clear(); }
  }
  const st = await api("/api/admin/status").catch(() => ({ configured: true }));
  const err = h("p", { class: "err" });
  const pw = h("input", { type: "password", placeholder: st.configured ? "Admin password" : "Choose an admin password (8+ characters)", "aria-label": "Password", autocomplete: st.configured ? "current-password" : "new-password" });
  const setupToken = h("input", { type: "password", placeholder: st.configured ? "Reset token (ADMIN_RESET_TOKEN)" : "Setup token (ADMIN_SETUP_TOKEN)", "aria-label": "Setup token", autocomplete: "off" });
  const hint = h("p", { style: "color:var(--mut);margin:0 0 16px;font-size:14px" }, st.configured ? "Enter your password to manage links." : "First visit: this deployment needs its ADMIN_SETUP_TOKEN, and the password you choose becomes the admin password.");
  const submit = h("button", { class: "btn", type: "submit" }, st.configured ? "Log in" : "Create password");
  let resetting = !st.configured;
  if (st.configured) setupToken.hidden = true;
  const swap = st.configured ? h("button", { type: "button", class: "btn sm", style: "margin-left:8px", onclick: () => {
    resetting = true;
    setupToken.hidden = false;
    pw.placeholder = "New admin password (8+ characters)";
    submit.textContent = "Replace password";
    hint.textContent = "Enter the deployment's ADMIN_RESET_TOKEN and a new password. It replaces the old one and signs out every other session.";
    swap.remove();
  } }, "Forgot the password?") : null;
  const form = h("form", { class: "card form", style: "max-width:460px;margin-top:40px", onsubmit: async e => {
    e.preventDefault(); err.textContent = "";
    const loggingIn = st.configured && !resetting;
    try {
      const d = await api(loggingIn ? "/api/admin/login" : "/api/admin/setup", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(loggingIn ? { password: pw.value } : { password: pw.value, setup_token: setupToken.value }) });
      adminTok.set(d.token); adminDashboard("");
    } catch (ex) { err.textContent = ex.message; }
  } },
    h("h2", { style: "margin:0 0 6px" }, st.configured ? "Admin login" : "Set up admin access"),
    hint, setupToken, pw, h("div", { style: "height:12px" }), h("div", {}, submit, swap || ""), err);
  app.replaceChildren(form);
}

async function adminDashboard(q) {
  const d = await adminApi("/overview?q=" + encodeURIComponent(q));
  const kpi = (l, v) => h("div", { class: "card kpi" }, h("small", {}, l), h("div", {}, fmt(v)));
  const act = (label, cls, fn) => h("button", { class: "btn sm " + cls, onclick: async () => { try { await fn(); adminDashboard(search.value); } catch (ex) { toast(ex.message); } } }, label);
  const search = h("input", { type: "search", placeholder: "Search code or URL", value: q, "aria-label": "Search links", style: "max-width:320px" });
  search.addEventListener("keydown", e => { if (e.key === "Enter") adminDashboard(search.value); });
  const rows = d.links.map(l => h("div", { class: "item", style: "cursor:default" },
    h("div", { class: "t" },
      h("b", {}, "/" + l.code, l.disabled ? h("span", { class: "badge" }, l.reason || "disabled") : "", l.reports ? h("span", { class: "badge" }, l.reports + " report" + (l.reports > 1 ? "s" : "")) : ""),
      h("span", {}, l.url)),
    h("span", { class: "pill" }, fmt(l.clicks) + " clicks"),
    l.disabled ? act("Enable", "ghost", () => adminApi(`/links/${l.code}/enable`, { method: "POST" })) : act("Disable", "ghost", () => adminApi(`/links/${l.code}/disable`, { method: "POST" })),
    act("Delete", "danger", async () => { if (confirm(`Delete /${l.code} and its analytics?`)) await adminApi(`/links/${l.code}`, { method: "DELETE" }); })));
  app.replaceChildren(
    h("div", { class: "sec-h" }, h("h2", {}, "Admin"), h("button", { class: "btn sm ghost", onclick: () => { adminTok.clear(); adminPage(); } }, "Log out")),
    h("div", { class: "kpis" }, kpi("Links", d.totals.links), kpi("Human clicks", d.totals.clicks), kpi("Reports", d.totals.reports), kpi("Disabled", d.totals.disabled)),
    h("div", { class: "row", style: "margin:18px 0" }, search, h("button", { class: "btn sm", onclick: () => adminDashboard(search.value) }, "Search")),
    rows.length ? h("div", { class: "list" }, rows) : h("div", { class: "card empty" }, "No links found."));
}

/* ---------- Router ---------- */
function route() {
  clearInterval(timer);
  const [, a, b, c] = location.hash.split("/");
  document.querySelectorAll("nav a").forEach(n => n.classList.remove("on"));
  if (a === "s" && b) { stats(decodeURIComponent(b), c); }
  else if (a === "admin") { adminPage(); }
  else if (a === "links") { $("#nav-links").classList.add("on"); myLinks(); }
  else { $("#nav-home").classList.add("on"); home(); }
  window.scrollTo(0, 0);
}
addEventListener("hashchange", route);
route();
