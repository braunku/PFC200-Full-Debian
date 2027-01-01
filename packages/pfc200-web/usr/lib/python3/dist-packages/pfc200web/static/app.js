"use strict";
// ---------------- helpers: everything from the controller goes in as text, never as HTML
const $ = (s, el = document) => el.querySelector(s);
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("on")) e[k] = v; else if (k === "class") e.className = v;
    else if (["value", "checked", "disabled", "selected", "hidden", "innerHTML"].includes(k)) e[k] = v; else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(9).filter(k => k != null && k !== false)); return e;
}
const fill = (el, ...kids) => { el.replaceChildren(...kids.flat(9).filter(k => k != null && k !== false)); return el; };
const TAB = Math.random().toString(36).slice(2);
async function api(path, body, method) {
  const o = { method: method || (body === undefined ? "GET" : "POST"), headers: { "X-Tab": TAB } };
  if (body instanceof Blob) o.body = body; else if (body !== undefined) { o.body = JSON.stringify(body); o.headers["Content-Type"] = "application/json"; }
  let r; try { r = await fetch("/api/" + path, o); } catch { throw new Error("The controller does not answer"); }
  const t = await r.text(); let d; try { d = JSON.parse(t); } catch { d = { error: t }; }
  if (r.status === 401) { if (S.state === "ok") start(); throw new Error("Please log in again"); }
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}
function toast(m, bad) { const d = h("div", { class: bad ? "bad" : "" }, m); $("#toast").append(d); setTimeout(() => d.remove(), bad ? 8000 : 3500); }
const go = (fn, ok) => async ev => {       // button handler: busy state, error message
  const b = ev && ev.currentTarget; if (ev && ev.preventDefault) ev.preventDefault(); if (b && "disabled" in b) b.disabled = true;
  try { const r = await fn(ev); if (ok) toast(ok); return r; } catch (e) { toast(e.message, true); } finally { if (b && "disabled" in b) b.disabled = false; }
};
const size = b => b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : b >= 1e6 ? Math.round(b / 1e6) + " MB" : Math.round(b / 1e3) + " kB";
const span = s => s >= 86400 ? `${Math.floor(s / 86400)} d ${Math.floor(s % 86400 / 3600)} h` : s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min` : `${Math.floor(s / 60)} min`;
const hex = (v, n = 4) => "0x" + v.toString(16).toUpperCase().padStart(n, "0");
const WORD = { good: "Good", warning: "Warning", critical: "Problem" }, SIGN = { good: "✓", warning: "!", critical: "✕" };
const badge = (state, text) => h("span", { class: "badge " + state }, h("span", { "aria-hidden": "true" }, SIGN[state] || ""), text || WORD[state]);
const field = (label, input) => h("label", { class: "f" }, label, input);
const select = (opts, value, attrs) => h("select", attrs, opts.map(o => { const [v, t] = Array.isArray(o) ? o : [o, o]; return h("option", { value: v, selected: String(v) === String(value) }, t); }));
const panel = (title, ...k) => h("section", { class: "panel" }, title && h("h2", null, title), ...k);
const fillBar = (used, total) => { const pc = Math.min(100, used / total * 100); return h("div", { class: "bar", role: "img", "aria-label": pc.toFixed(0) + " percent used" }, h("i", { style: `width:${pc}%` })); };
const table = (heads, rows, cls) => h("div", { class: "scroll" }, h("table", { class: cls || "" }, h("thead", null, h("tr", null, heads.map(x => h("th", { class: x[0] === ">" ? "num" : "" }, x.replace(/^>/, ""))))), h("tbody", null, rows.map(r => h("tr", null, r.map((c, i) => h("td", { class: heads[i][0] === ">" ? "num" : "" }, c)))))));
const toggle = (on, label, fn, disabled) => h("button", { type: "button", class: "sw", role: "switch", "aria-checked": String(!!on), "aria-label": label, disabled: !!disabled, onclick: fn });
const store = (k, v) => { try { if (v === undefined) return JSON.parse(localStorage.getItem(k)); localStorage.setItem(k, JSON.stringify(v)); } catch { return null; } };
function ask(title, text, button, danger) {
  return new Promise(res => {
    const d = h("dialog", null, h("h2", null, title), h("p", null, text), h("div", { class: "row", style: "justify-content:flex-end;margin:14px 0 0" }, h("button", { onclick: () => d.close() }, "Cancel"), h("button", { class: danger ? "danger" : "primary", onclick: () => d.close("yes") }, button)));
    d.onclose = () => { d.remove(); res(d.returnValue === "yes"); }; document.body.append(d); d.showModal();
  });
}

// ---------------- frame
const ICON = {
  status: '<path d="M3 12h4l3-8 4 16 3-8h4"/>', io: '<rect x="3" y="4" width="8" height="16" rx="1"/><rect x="11" y="4" width="5" height="16"/><rect x="16" y="4" width="5" height="16"/><path d="M13.5 8v.01M18.5 8v.01"/>',
  server: '<rect x="4" y="3" width="16" height="7" rx="1.5"/><rect x="4" y="14" width="16" height="7" rx="1.5"/><path d="M8 6.5v.01M8 17.5v.01M12 10v4"/>', client: '<path d="M4 8h13l-3-3M20 16H7l3 3"/>',
  mqtt: '<path d="M4 20a16 16 0 0 0-1-1M3 11a10 10 0 0 1 10 10M3 4a17 17 0 0 1 17 17"/><circle cx="4.5" cy="19.5" r="1.2"/>', broker: '<circle cx="12" cy="12" r="3"/><circle cx="4.5" cy="5" r="2"/><circle cx="19.5" cy="5" r="2"/><circle cx="12" cy="21" r="1.8"/><path d="M6 6.5l3.8 3.4M18 6.5l-3.8 3.4M12 15v4"/>',
  panel: '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 7v.01M8 11v.01M8 15v.01M12 11h4M14 8v6"/>', eip: '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="3" y="16" width="6" height="5" rx="1"/><rect x="15" y="16" width="6" height="5" rx="1"/><path d="M12 8v4M6 16v-4h12v4"/>', opcua: '<path d="M4 7h7v10H4zM13 4h7v6h-7zM13 14h7v6h-7zM11 12h1"/>',
  data: '<path d="M12 3l8 4-8 4-8-4zM4 12l8 4 8-4M4 17l8 4 8-4"/>',
  logs: '<path d="M6 3h9l4 4v14H6zM9 11h7M9 15h7"/>', storage: '<path d="M7 3h8l4 4v14H5V5zM9 3v5M12 3v5M15 4v4"/>', shell: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M12 15h5"/>',
  setup: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
};
const PAGES = { status: ["Status", pStatus], io: ["I/O modules", pIo], panel: ["Front panel", pPanel], data: ["Data layer", pData], server: ["Modbus server", pServer], client: ["Modbus client", pClient], mqtt: ["MQTT", pMqtt], broker: ["MQTT broker", pBroker], eip: ["EtherNet/IP", pEip], opcua: ["OPC UA", pOpcua], logs: ["Logs", pLogs], storage: ["Storage", pStorage], shell: ["Shell", pShell], setup: ["Setup", pSetup] };
const S = { state: "" }; let leave = [], page = 0;
const logo = () => h("div", { class: "logo" + (S.own_logo ? " own" : "") }, h("img", { src: "/api/logo?" + (S.logoRev || 0), alt: S.name || "Logo" }));
function themeSwitch() {
  const el = h("div", { class: "seg", role: "group", "aria-label": "Colours" }), names = { light: "Light", dark: "Dark", system: "System" };
  const draw = () => fill(el, Object.entries(names).map(([k, t]) => h("button", { type: "button", class: Theme.get() === k ? "on" : "", "aria-pressed": String(Theme.get() === k), onclick: () => { Theme.set(k); draw(); } }, t))); draw(); return el;
}
// repeat fn while the page is open; never overlaps, pauses in hidden tabs
function every(ms, fn, evenHidden) {
  const me = page; let t; const tick = async () => { if (me !== page) return; if (evenHidden || !document.hidden) try { await fn(); offline(false); } catch (e) { offline(true, e.message); } if (me === page) t = setTimeout(tick, ms); };
  leave.push(() => clearTimeout(t)); return tick();
}
function offline(on, m) { const e = $("#offline"); if (e) { e.hidden = !on; if (on) e.textContent = m; } }
async function start() {
  leave.forEach(f => f()); leave = []; page++;
  if (location.hash.startsWith("#confirm=")) {
    const token = location.hash.slice(9); history.replaceState(null, "", "/");
    try { await api("network/confirm", { token }); toast("The new network settings are kept"); } catch (e) { toast(e.message, true); }
  }
  try { Object.assign(S, await api("session")); } catch (e) { fill($("#root"), h("div", { id: "gate" }, h("p", null, e.message))); return setTimeout(start, 4000); }
  document.title = S.name || S.hostname;
  if (S.state !== "ok") return gate();
  fill($("#root"), h("div", { id: "app" }, h("div", { id: "side" }, logo(), h("div", { class: "who" }, h("b", null, S.name || "PFC200"), h("span", null, S.hostname)),
    h("button", { id: "menu", class: "small", onclick: () => $("#side").classList.toggle("open") }, "Menu"),
    Object.entries(PAGES).map(([k, [t]]) => h("a", { class: "nav", href: "#" + k, "data-p": k }, h("svg", null), t)),
    h("div", { class: "foot" }, themeSwitch(), h("button", { class: "small", onclick: go(async () => { await api("logout", {}); start(); }) }, "Log out"), h("span", null, "PFC200 Full Debian. Not made or endorsed by WAGO."))),
    h("main", null, h("div", { id: "offline", class: "note critical", hidden: true }), h("div", { id: "page" }))));
  for (const a of document.querySelectorAll("a.nav")) a.firstChild.outerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${ICON[a.dataset.p]}</svg>`;
  route();
}
function route() {
  if (S.state !== "ok") return;
  let k = location.hash.slice(1); if (!PAGES[k]) k = "status";
  leave.forEach(f => f()); leave = []; page++; offline(false); $("#side").classList.remove("open");
  document.querySelectorAll("a.nav").forEach(a => { a.classList.toggle("on", a.dataset.p === k); a.toggleAttribute("aria-current", a.dataset.p === k); });
  const el = fill($("#page"), h("div", { class: "head" }, h("h1", null, PAGES[k][0]))); PAGES[k][1](el, $(".head", el));
}
window.onhashchange = route;
function gate() {
  const setup = S.state === "setup", code = h("input", { autocomplete: "one-time-code", required: true, placeholder: "XXXX-XXXX" }), user = h("input", { autocomplete: "username", value: "admin", hidden: true }),
    p1 = h("input", { type: "password", autocomplete: setup ? "new-password" : "current-password", required: true, minlength: setup ? 10 : 1 }), p2 = h("input", { type: "password", autocomplete: "new-password", required: true });
  const send = async ev => {
    ev.preventDefault(); const b = $("button.primary", ev.target); b.disabled = true;
    try { if (setup) { if (p1.value !== p2.value) throw new Error("The two passwords differ"); await api("setup", { code: code.value, password: p1.value }); } else await api("login", { password: p1.value }); await start(); }
    catch (e) { toast(e.message, true); b.disabled = false; }
  };
  fill($("#root"), h("div", { id: "gate" }, h("form", { onsubmit: send }, logo(), h("div", null, h("h1", null, S.name || "PFC200"), h("div", { class: "muted" }, S.hostname)),
    setup && h("p", { style: "margin:0" }, "First visit: choose the password for these pages. The setup code is shown at the login prompt of the service port, or over SSH with ", h("code", null, "sudo pfc200-web --setup-code"), "."),
    user, setup && field("Setup code", code), field(setup ? "New password (10 characters or more)" : "Password", p1), setup && field("New password again", p2), h("button", { class: "primary" }, setup ? "Save password" : "Log in"),
    !S.secure && h("div", { class: "muted", style: "font-size:13px" }, S.https ? h("span", null, "This connection is not encrypted. ", h("a", { href: "https://" + location.hostname }, "Use the encrypted page")) : "This connection is not encrypted. Use it only in a network you trust."), themeSwitch())));
  (setup ? code : p1).focus();
}

// ---------------- status
function trend(rows, table) {
  const NAMES = ["Processor", "Memory", S.bootName || "Storage"], COLORS = ["var(--cpu)", "var(--mem)", "var(--disk)"];
  const last = rows[rows.length - 1] || [0, 0, 0, 0], legend = h("div", { class: "legend" }, NAMES.map((n, i) => h("span", null, h("i", { style: "background:" + COLORS[i] }), n + " ", h("b", null, last[i + 1].toFixed(0) + " %"))));
  if (rows.length < 2) return h("div", null, legend, h("p", { class: "muted" }, "Collecting data. The first points appear in a few seconds."));
  const clock = t => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (table) { const step = Math.max(1, Math.floor(rows.length / 30)); return h("div", null, legend, h("div", { style: "max-height:240px;overflow:auto" }, tableEl(["Time", ...NAMES.map(n => ">" + n + " %")], rows.filter((_, i) => (rows.length - 1 - i) % step === 0).reverse().map(r => [clock(r[0]), ...r.slice(1).map(v => v.toFixed(1))])))); }
  const box = h("div", { class: "chart", tabindex: "0", role: "img", "aria-label": "Trend: " + NAMES.map((n, i) => `${n} now ${last[i + 1].toFixed(0)} percent`).join(", ") });
  const W = Math.max(300, ($("#page").clientWidth || 800) - 38), H = 240, L = 40, R = 12, T = 10, B = 24, t0 = rows[0][0], t1 = last[0], x = t => L + (t - t0) / Math.max(1, t1 - t0) * (W - L - R), y = v => T + (100 - v) / 100 * (H - T - B);
  let s = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">`;
  for (const v of [0, 25, 50, 75, 100]) s += `<line class="g" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 7}" y="${y(v) + 4}" text-anchor="end">${v}%</text>`;
  const n = W < 520 ? 3 : 6; for (let i = 0; i <= n; i++) { const t = t0 + (t1 - t0) * i / n; s += `<text x="${x(t)}" y="${H - 6}" text-anchor="${i ? i === n ? "end" : "middle" : "start"}">${clock(t)}</text>`; }
  for (let i = 2; i >= 0; i--) { let d = "", prev = 0; for (const r of rows) { d += (prev && r[0] - prev < 200 ? "L" : "M") + x(r[0]).toFixed(1) + " " + y(r[i + 1]).toFixed(1); prev = r[0]; } s += `<path d="${d}" style="stroke:${COLORS[i]}"/>`; }
  box.innerHTML = s + `<line class="x" y1="${T}" y2="${H - B}" stroke="var(--muted)" visibility="hidden"/></svg>`;
  const tip = h("div", { class: "tip", hidden: true }), cross = $(".x", box); box.append(tip); let at = rows.length - 1;
  const show = i => {
    at = Math.max(0, Math.min(rows.length - 1, i)); const r = rows[at], px = x(r[0]) / W * box.clientWidth; cross.setAttribute("x1", x(r[0])); cross.setAttribute("x2", x(r[0])); cross.setAttribute("visibility", "visible");
    fill(tip, h("div", { class: "muted" }, clock(r[0])), NAMES.map((n, k) => h("div", null, h("i", { style: "background:" + COLORS[k] }), h("b", null, r[k + 1].toFixed(1) + " %"), " " + n))); tip.hidden = false;
    tip.style.left = (px > box.clientWidth / 2 ? px - tip.offsetWidth - 12 : px + 12) + "px";
  };
  const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
  box.onpointermove = e => { const b = box.getBoundingClientRect(), t = t0 + ((e.clientX - b.left) / b.width * W - L) / (W - L - R) * (t1 - t0); let lo = 0, hi = rows.length - 1; while (lo < hi) { const m = lo + hi >> 1; rows[m][0] < t ? lo = m + 1 : hi = m; } show(lo && t - rows[lo - 1][0] < rows[lo][0] - t ? lo - 1 : lo); };
  box.onpointerleave = hide; box.onfocus = () => show(at); box.onblur = hide; box.onkeydown = e => { const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (d) { e.preventDefault(); show(at + d); } };
  return h("div", null, legend, box);
}
const tableEl = table;
function pStatus(el, head) {
  const tiles = h("div", { class: "tiles" }), chart = h("div"), checks = h("div"), info = h("div"), ports = h("div"); let range = "1h", asTable = false, rows = [];
  const draw = () => { if (!chart.matches(":hover") && !chart.contains(document.activeElement)) fill(chart, trend(rows, asTable)); };
  const seg = h("div", { class: "seg" }), drawSeg = () => fill(seg, [["10m", "10 min"], ["1h", "1 hour"], ["24h", "24 hours"]].map(([k, t]) => h("button", { class: range === k ? "on" : "", "aria-pressed": String(range === k), onclick: async () => { range = k; drawSeg(); await load(); fill(chart, trend(rows, asTable)); } }, t))); drawSeg();
  const load = async () => { rows = await api("history?range=" + (range === "24h" ? "24h" : "1h")); if (range === "10m") rows = rows.filter(r => r[0] > rows[rows.length - 1][0] - 600); };
  const tb = h("button", { class: "small", onclick: () => { asTable = !asTable; tb.textContent = asTable ? "Show graph" : "Show table"; fill(chart, trend(rows, asTable)); } }, "Show table");
  const front = panelBox(), frontP = panel(null, h("div", { class: "row mid" }, h("h2", { style: "margin:0" }, "Front panel"), h("span", { class: "grow" }), h("a", { href: "#panel" }, "Settings")), front.el); frontP.hidden = true;
  el.append(tiles, overviewPanel(), frontP, h("section", { class: "panel" }, h("div", { class: "row mid" }, h("h2", { style: "margin:0" }, "Utilisation"), h("span", { class: "grow" }), seg, tb), chart), h("div", { class: "cols" }, panel("Health", checks), panel("Open ports", ports), panel("Controller", info)));
  const tile = (k, v, s, c, ...more) => h("div", { class: "tile" }, h("div", { class: "k" }, k), h("div", { class: "v " + (c || "") }, v), h("div", { class: "s" }, ...[s].flat()), ...more);
  const other = k => h("div", { class: "more" }, h("div", { class: "k" }, k.name, h("b", null, (k.used / k.total * 100).toFixed(0) + " %")), fillBar(k.used, k.total), h("div", { class: "s" }, `${size(k.used)} of ${size(k.total)}`));
  every(5000, async () => {
    const d = await api("status"); S.bootName = d.boot.name; await load(); draw(); frontP.hidden = !d.panel; front.draw(d.panel);
    const worst = ["critical", "warning"].find(x => d.health.some(i => i.state === x)) || "good", open = d.ports.filter(p => !p.local);
    fill(tiles, tile("Overall health", WORD[worst], worst === "good" ? "all checks passed" : d.health.filter(i => i.state !== "good").map(i => i.name).join(", "), worst), tile("Open ports", String(open.length), "reachable from the network"),
      tile("Processor", d.now[0].toFixed(0) + " %", "load " + d.load[0].toFixed(2)), tile("Memory", d.now[1].toFixed(0) + " %", `${size(d.memory.used)} of ${size(d.memory.total)}`), tile(d.boot.name, d.now[2].toFixed(0) + " %", [d.disks.length > 0 && fillBar(d.disk.used, d.disk.total), `${size(d.disk.used)} of ${size(d.disk.total)}`].filter(Boolean), "", d.disks.map(other)), tile("Running for", span(d.uptime), new Date(d.time * 1000).toLocaleString()));
    fill(checks, tableEl(["Check", "State", "Details"], d.health.map(i => [i.name, badge(i.state), i.text])));
    fill(ports, tableEl(["Port", "Program", "Reachable from"], d.ports.map(p => [`${p.port}/${p.proto}`, p.program, p.local ? h("span", { class: "muted" }, "this controller only") : "network"])));
    fill(info, h("dl", { class: "dl" }, [["Model", d.model], ["System", d.os], ["Kernel", d.kernel], ["Started from", `${d.boot.name} (${d.boot.device})`], ...d.links.map(l => ["Port " + l.name, l.up ? `${l.addresses.join(", ") || "no address"}, ${l.speed} Mbit/s` : "no cable"]), ["MAC address", d.links.map(l => l.mac).join(", ")]].flatMap(([a, b]) => [h("dt", null, a), h("dd", null, b)])));
  });
}

// ---------------- I/O modules
const LED8 = [35.5, 73.5].flatMap(x => [129.5, 148, 167.5, 185.5].map(y => [x, y])), LED16 = [121, 143.5, 165.5, 188, 212, 234.5, 256, 279.5].flatMap(y => [[37.5, y], [70.5, y]]), LED4 = [[22.5, 139], [67.5, 139], [22.5, 179.5], [67.5, 179.5]];
window.lookOf = m => look({ type: m.type, ins: { length: m.ins }, outs: { length: m.outs } });
function look(m) {
  const n = Math.max(m.ins.length, m.outs.length);
  if (m.type === "DI") return n > 8 ? ["di16", LED16, "sq"] : ["di8", LED8, "rect"];
  if (m.type === "DO" || m.type === "DIO") return n > 8 ? ["do16", LED16, "sq"] : ["do8", LED8, "rect"];
  if (m.type === "AI") return n > 4 ? ["ai8", LED8, "rect"] : ["ai4", LED4, "round"];
  if (m.type === "AO") return n > 4 ? ["ai8", LED8, "rect"] : ["ao", LED4, "round"];
  return ["serial", LED8, "rect"];
}
// LED positions on the controller pictures (358 x 470), taken from the pictures
const HEAD_W = 358, HEAD_H = 470, HEAD_LEDS = { u6: [163.3, 46.5], u5: [163.3, 70.8], u4: [163.3, 95.2], u3: [163.3, 119.7], u2: [163.3, 144], u1: [163.3, 168.3], sys: [195, 46.5], run: [195, 70.8], io: [195, 95.2], ms: [195, 119.7], ns: [195, 144], u7: [195, 168.3] };
const PORT_LEDS = { 8212: { x1: [27.5, 287.5], x2: [27.5, 370.5] }, 8210: { x1: [27.5, 30.5], x2: [27.5, 113.5], x11: [27.5, 287.5], x12: [27.5, 370.5] } };
function headEl(kind) {
  const led = (id, [x, y], w, hh, c) => h("i", { class: "led " + c, "data-led": id, "data-c": c, style: `left:${x / HEAD_W * 100}%;top:${y / HEAD_H * 100}%;width:${w / HEAD_W * 100}%;height:${hh / HEAD_H * 100}%` });
  return h("div", { class: "mod" }, h("img", { src: `/static/modules/${kind}.png`, alt: "Controller 750-" + kind }), Object.entries(HEAD_LEDS).map(([k, p]) => led(k, p, 16.5, 16.5, "head")), Object.entries(PORT_LEDS[kind]).map(([k, p]) => led(k, p, 5.5, 9.5, "port")), h("span", { class: "opslide", hidden: true, role: "img" }, h("i")));
}
// Modbus address of an input or output; the second area starts after 256 words or 512 bits
const regAddr = (out, w) => w < 256 ? (out ? 0x200 : 0) + w : (out ? 0x7000 : 0x6000) + w - 256, bitAddr = (out, b) => b < 512 ? (out ? 0x200 : 0) + b : (out ? 0x9000 : 0x8000) + b - 512;
const KIND = { DI: "Digital input", DO: "Digital output", DIO: "Digital in/out", AI: "Analog input", AO: "Analog output", SPECIAL: "Specialty", UNKNOWN: "Unknown" };
const DIAG = { rtd: "Broken-wire / short-circuit detection: RTD (850 °C / −200 °C limit)", rtd_150: "Broken-wire / short-circuit detection: RTD (150 °C / −30 °C limit)", lowbits_4_20: "Broken-wire detection: 4–20 mA status bits" };
const rangeText = (a, n) => n > 1 ? `${a}–${a + n - 1}` : String(a);
function pIo(el, head) {
  const info = h("div", { class: "infobar" }), rack = h("div", { id: "rack" }), cards = h("div", { class: "cards" }), err = h("div"), saved = Math.min(125, Math.max(50, store("rack") || 100)); let shape = "", io;
  const manual = h("button", { hidden: true, onclick: go(async () => {
    if (io.mine) { await api("io/manual_end", {}); toast("Manual mode off, all outputs off"); }
    else if (await ask("Switch manual mode on?", "You can then switch real outputs from this page, whatever is connected to them. Modbus, EtherNet/IP, OPC UA, the data layer and MQTT cannot write in the meantime. When you leave this page or the browser loses the connection, all outputs go off.", "Manual mode on", true)) await api("io/manual", { start: true });
    await load(); }) });
  const off = h("button", { class: "danger", hidden: true, onclick: go(async () => { for (const m of io.modules) for (const c of m.outs) if (c.v) await api("io/write", { [m.id & 0x8000 ? "bit" : "word"]: c.at, value: 0 }); await load(); }, "All outputs off") }, "All outputs off");
  head.append(h("span", { class: "grow" }), off, manual, h("button", { onclick: go(async () => { await api("io/rescan", {}); setTimeout(() => load().catch(() => { }), 1500); }, "Looking for modules. Outputs go off for a moment.") }, "Scan again"));
  const pct = h("span", null, saved + "%"), size = h("input", { type: "range", min: 50, max: 125, value: saved, "aria-label": "Size of the picture", oninput: () => { rack.style.setProperty("--h", 4.6 * size.value + "px"); pct.textContent = size.value + "%"; store("rack", +size.value); } }); rack.style.setProperty("--h", 4.6 * saved + "px");
  const by = select([["auto", "Automatic: Modbus, EtherNet/IP, OPC UA, data layer, MQTT; the first that is on"], ["modbus", "Modbus"], ["eip", "EtherNet/IP"], ["opcua", "OPC UA"], ["data", "Data layer"], ["mqtt", "MQTT"]], "auto", { onchange: ev => go(async () => { by.blur(); await api("io/config", { writer: by.value }); await load(); }, "Saved. The outputs were switched off.")(ev) }), byRow = h("div", { class: "row mid" }, h("label", { class: "c" }, "Outputs may be set by", by), h("span", { class: "muted" }, "Only one at a time. All others can read."));
  const box = h("section", { class: "rackbox" }, rack, h("label", { class: "c muted" }, "Size", size, pct));
  el.append(err, h("div", { class: "kinds" }, ["DI", "DO", "AI", "AO", "SPECIAL"].map(k => h("span", null, h("i", { class: "band " + k }), KIND[k]))), info, byRow, box, cards);
  const led = (p, i, c) => { const e = $(`[data-m="${p}-${i}"]`, rack); if (e) e.className = `led ${e.dataset.s} ${c}`; };
  const write = q => go(async () => { await api("io/write", q); await load(); });
  const locked = () => io.mine ? "" : "Switch manual mode on to change outputs";
  function card(m) {
    const d = m.id & 0x8000, n = Math.max(m.ins.length, m.outs.length), b = [], id = (p, i) => ({ "data-v": `${m.pos}${p}${i}` });
    if (d) {
      if (m.ins.length) b.push(h("div", { class: "chan" }, m.ins.map((c, i) => h("div", { class: "di", title: "Modbus discrete input " + bitAddr(0, c.at) }, h("i", { class: "lamp", ...id("i", i) }), "DI " + (i + 1)))));
      if (m.outs.length) b.push(h("div", { class: "chan" }, m.outs.map((c, i) => h("button", { class: "do", type: "button", title: "Modbus coil " + bitAddr(1, c.at), ...id("o", i), onclick: ev => write({ bit: c.at, value: ev.currentTarget.classList.contains("on") ? 0 : 1 })(ev) }, `DO ${i + 1}: OFF`))));
    } else if (m.type === "AI") b.push(table(["Ch", "Raw", "Hex", "Value", ...(m.diag ? ["Sensor"] : [])], m.ins.map((c, i) => [i + 1, h("span", { class: "mono", ...id("i", i) }), h("span", { class: "mono", ...id("ih", i) }), h("b", id("ie", i)), ...(m.diag ? [h("span", id("id", i))] : [])]), "tight"), m.diag && h("div", { class: "fine" }, DIAG[m.diag]));
    else if (m.type === "AO") b.push(table(["Ch", "Raw", "Value", "Set raw value"], m.outs.map((c, i) => {
      const num = h("input", { type: "number", min: -32768, max: 65535, value: c.v, "aria-label": `Raw value of output ${i + 1}`, oninput: () => sl.value = num.value }), sl = h("input", { type: "range", min: 0, max: 32767, value: c.v, "aria-label": `Slider for output ${i + 1}`, oninput: () => num.value = sl.value }), send = v => write({ word: c.at, value: v & 0xffff });
      return [i + 1, h("span", { class: "mono", ...id("o", i) }), h("b", id("oe", i)), h("form", { class: "ao", onsubmit: ev => { ev.preventDefault(); send(+num.value)(); } }, sl, num, h("button", { class: "small primary" }, "Set"), h("button", { class: "small", type: "button", onclick: ev => { num.value = sl.value = 0; send(0)(ev); } }, "0"))]; }), "tight"));
    else {
      for (const [t, p, list] of [["In", "raw-i", m.ins], ["Out", "raw-o", m.outs]]) if (list.length) b.push(h("div", { class: "fine" }, t + ": ", h("span", { class: "mono", ...id(p, 0) })));
      if (m.outs.length) { const w = h("input", { type: "number", min: 1, max: m.outs.length, value: 1, "aria-label": "Word" }), v = h("input", { value: "0", "aria-label": "Value" }); b.push(h("form", { class: "ao", onsubmit: ev => { ev.preventDefault(); go(async () => { const o = m.outs[w.value - 1]; if (!o) throw new Error("There is no such word"); await api("io/write", { word: o.at, value: parseNum(v.value, "Value") & 0xffff }); await load(); })(); } }, "Word ", w, " value ", v, h("button", { class: "small primary" }, "Set"))); }
      if (!n) b.push(h("div", { class: "muted" }, "This module has no process data."));
    }
    const addr = []; for (const [out, l] of [[0, m.ins], [1, m.outs]]) if (l.length) addr.push(d ? `${out ? "coils" : "discrete inputs"} ${rangeText(bitAddr(out, l[0].at), l.length)}` : `${out ? "output" : "input"} registers ${rangeText(regAddr(out, l[0].at), l.length)}`);
    const title = d ? `${KIND[m.type]}, ${n} ch` : m.key;
    return h("section", { class: "card " + m.type, id: "card-" + m.pos }, h("header", null, h("div", null, h("b", null, `#${m.pos} ${title}`), " ", h("span", { "data-f": m.pos }), h("div", null, d ? m.part ? `${m.part} or similar` : title : m.text)), h("div", null, d ? `${n} bits` : `${m.ins.length}/${m.outs.length} words`, h("br"), "ID " + hex(m.id))), h("div", { class: "body" }, b, addr.length > 0 && h("div", { class: "fine" }, "Modbus " + addr.join(", "))));
  }
  function draw() {
    const run = io.running; manual.hidden = !run; off.hidden = !io.mine; manual.textContent = io.mine ? "End manual mode" : "Manual mode"; manual.className = io.mine ? "primary" : ""; manual.disabled = io.manual && !io.mine; box.classList.toggle("manual", !!io.mine);
    const i = io.image, w = io.modbus && io.modbus.watchdog, cell = (k, ...v) => h("div", null, h("span", null, k), h("div", null, v));
    fill(info, cell("Controller", "750-8212 ", io.simulated && badge("warning", "Simulated")), cell("Modules", String(io.modules.length)), i && [cell("Analog in / out", `${i.in_first / 16} / ${i.out_first / 16} words`), cell("Digital in / out", `${i.in_bits - i.in_first} / ${i.out_bits - i.out_first} bits`)], w && cell("Watchdog", ["off", "running", "expired"][w.state]),
      cell("Module bus", run ? badge("good", "OK, I/O LED green") : badge("critical", "Stopped")), io.writer && cell("Outputs are set by", io.mine ? badge("warning", "This page (manual mode)") : io.manual ? badge("warning", "Manual mode in another window") : WRITER[io.writer] + (io.panel.switch.blocked.includes("outputs") ? " (held at STOP)" : "")));
    byRow.hidden = !io.config; if (io.config && document.activeElement !== by) by.value = io.config.writer;
    fill(err, !run && h("div", { class: "note critical" }, io.missing ? "The I/O bus needs three files from WAGO's firmware that may not be distributed with this system. See “Turn on the I/O modules” in docs/INSTALL.md of the project." : "No connection to the modules: " + (io.offline || io.error) + ". Check that every module is seated and the end module is fitted. The controller keeps trying."));
    const key = JSON.stringify([run, io.head, io.modules.map(m => [m.id, m.part, m.ins.length, m.outs.length])]);
    if (key !== shape) {
      shape = key; const kind = io.head || "8212";
      fill(rack, headEl(kind), io.modules.map(m => { const [img, pts, s] = look(m), n = Math.min(pts.length, Math.max(m.ins.length, m.outs.length)), w = { do8: 109, ai8: 109 }[img] || 108, label = m.id & 0x8000 ? m.part || `${Math.max(m.ins.length, m.outs.length)}${m.type}` : m.key;
        return h("button", { class: "mod" + (s === "sq" ? " tall" : ""), "data-pos": m.pos, title: `#${m.pos} ${label}: ${KIND[m.type]}`, onclick: () => { const c = $("#card-" + m.pos); c.scrollIntoView({ behavior: "smooth", block: "center" }); c.classList.remove("flash"); void c.offsetWidth; c.classList.add("flash"); } }, h("img", { src: `/static/modules/${img}.png`, alt: "" }), h("span", { class: "band " + m.type }, { SPECIAL: "SER", UNKNOWN: "?" }[m.type] || m.type),
          pts.slice(0, n).map(([x, y], i) => h("i", { class: "led " + s, "data-m": `${m.pos}-${i}`, "data-s": s, style: `left:${x / w * 100}%;top:${y / 9.08}%;width:${{ rect: 16, sq: 13, round: 30 }[s] / w * 100}%;height:${{ rect: 8, sq: 12, round: 30 }[s] / 9.08}%` })), h("span", { class: "pl" }, label), h("span", { class: "pos" }, String(m.pos))); }),
        run && h("div", { class: "mod", title: "750-600 end module" }, h("img", { src: "/static/modules/600.png", alt: "End module" }), h("span", { class: "pl" }, "750-600")));
      fill(cards, io.modules.map(card));
    }
    for (const [k, v] of [...Object.entries(io.leds || {}), ...Object.entries(io.links || {}).map(([k, v]) => [k, v ? "g" : ""])]) { const e = $(`[data-led="${k}"]`, rack); if (e) e.className = `led ${e.dataset.c} ${v || "off"}`; }
    const op = $(".opslide", rack), at = io.panel && io.panel.switch.position; if (op) { op.hidden = !["run", "stop", "reset"].includes(at); op.className = "opslide " + at; op.title = `Switch at ${(at || "").toUpperCase()}`; op.setAttribute("aria-label", op.title); }
    const set = (k, t) => { const e = $(`[data-v="${k}"]`, cards); if (e && e.textContent !== t) e.textContent = t; return e; };
    for (const m of io.modules) {
      const p = m.pos, d = m.id & 0x8000, list = m.outs.length ? m.outs : m.ins, bad = m.ins.filter(c => c.diag).length;
      list.forEach((c, i) => led(p, i, d ? c.v ? "g" : "" : c.diag ? "r" : c.v ? "g" : ""));
      if (d) { m.ins.forEach((c, i) => $(`[data-v="${p}i${i}"]`, cards).classList.toggle("on", !!c.v)); m.outs.forEach((c, i) => { const e = set(`${p}o${i}`, `DO ${i + 1}: ${c.v ? "ON" : "OFF"}`); e.classList.toggle("on", !!c.v); e.setAttribute("aria-pressed", String(!!c.v)); }); }
      else if (m.type === "AI") m.ins.forEach((c, i) => { set(`${p}i${i}`, String(c.v)); set(`${p}ih${i}`, hex(c.v)); set(`${p}ie${i}`, c.eng != null ? `${c.eng} ${m.unit}` : ""); const e = set(`${p}id${i}`, c.diag ? "⚠ " + c.diag : "OK"); if (e) e.className = c.diag ? "bad" : "muted"; });
      else if (m.type === "AO") m.outs.forEach((c, i) => { set(`${p}o${i}`, String(c.v)); set(`${p}oe${i}`, c.eng != null ? `${c.eng} ${m.unit}` : ""); });
      else { set(`${p}raw-i0`, m.ins.map(c => hex(c.v)).join(" ")); set(`${p}raw-o0`, m.outs.map(c => hex(c.v)).join(" ")); }
      fill($(`[data-f="${p}"]`, cards), bad > 0 && badge("critical", `${bad} sensor fault${bad > 1 ? "s" : ""}`));
    }
    for (const e of cards.querySelectorAll(".do, .ao input, .ao button")) { e.disabled = !io.mine; if (e.classList.contains("do")) e.classList.toggle("lock", !io.mine); }
    cards.title = locked();
  }
  const me = page; async function load() { const d = await api("io"); if (me !== page) return; io = d; draw(); }
  every(700, load); every(4000, async () => { if (io && io.mine) await api("io/manual", {}).catch(e => toast(e.message, true)); }, true);
  const bye = () => { if (io && io.mine) fetch("/api/io/manual_end", { method: "POST", headers: { "X-Tab": TAB }, keepalive: true }); }; addEventListener("pagehide", bye); leave.push(() => { bye(); removeEventListener("pagehide", bye); });
}

// ---------------- Modbus server
function pServer(el) {
  const top = h("div"), state = h("div"), map = h("div"); let d; el.append(top, h("div", { class: "cols" }, panel("Connections", state), panel("Process image", map)));
  const set = q => go(async () => { d = await api("io/config", q); form(); }, "Saved");
  const form = () => {
    const c = d.config; if (!c) return fill(top, h("div", { class: "note critical" }, "The I/O service is not running: " + d.offline));
    const num = (k, lo, hi) => h("input", { type: "number", min: lo, max: hi, value: c[k], style: "width:100px" }), port = num("port", 1, 65535), cyc = num("cycle_ms", 5, 1000), unit = num("unit", 1, 247), baud = select([1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200], c.baud), parity = select([["E", "even"], ["N", "none"], ["O", "odd"]], c.parity), stop = select([1, 2], c.stop), item = select([[8212, "750-8212 (this controller)"], [352, "750-352 coupler"], [362, "750-362 coupler"], ...([8212, 352, 362].includes(c.item) ? [] : [[c.item, String(c.item)]])], c.item);
    const save = get => h("button", { class: "primary", onclick: set2(get) }, "Save"), set2 = get => ev => set(get())(ev);
    fill(top, h("section", { class: "panel" }, h("p", null, "While a server is on, the controller answers like a WAGO coupler. Anyone who reaches it can read the inputs and write the outputs, because Modbus has no password. EtherNet/IP, OPC UA and MQTT can then only read, unless you choose one of them on the page I/O modules."),
      h("fieldset", null, h("legend", null, "Modbus TCP"), h("div", { class: "row mid" }, toggle(c.modbus, "Modbus TCP server", set({ modbus: !c.modbus })), h("b", null, c.modbus ? "On" : "Off"), d.modbus.error && badge("critical", d.modbus.error)), h("div", { class: "row" }, field("TCP port", port), save(() => ({ port: +port.value })))),
      h("fieldset", { disabled: !d.serial }, h("legend", null, "Modbus RTU"), !d.serial && h("p", { class: "muted" }, "This controller has no serial port."), h("div", { class: "row mid" }, toggle(c.rtu, "Modbus RTU server", set({ rtu: !c.rtu })), h("b", null, c.rtu ? "On" : "Off"), d.rtu.error && badge("critical", d.rtu.error)),
        h("div", { class: "row" }, field("Unit", unit), field("Baud rate", baud), field("Parity", parity), field("Stop bits", stop), save(() => ({ unit: +unit.value, baud: +baud.value, parity: parity.value, stop: +stop.value }))), h("p", { class: "muted" }, "Port X3. RS-232 or RS-485 is chosen under Setup. While this is on, the Modbus client cannot use the port.")),
      h("fieldset", null, h("legend", null, "Both"), h("div", { class: "row" }, field("Reports itself as (0x2012, 0x2030)", item), field("Bus cycle in ms", cyc), save(() => ({ item: +item.value, cycle_ms: +cyc.value }))))));
  };
  every(2000, async () => {
    const first = !d, n = await api("io"); const changed = !d || JSON.stringify(d.config) !== JSON.stringify(n.config); d = n; if (first || changed) form(); if (!d.config) return;
    const w = d.modbus.watchdog; fill(state, h("dl", { class: "dl" }, [["Requests, TCP and RTU", String(d.modbus.requests)], ...(d.config.rtu ? [["RTU", d.rtu.last ? `${d.rtu.requests} requests, last ${new Date(d.rtu.last * 1000).toLocaleTimeString()}, ${d.rtu.errors} damaged or foreign frames` : "no request yet"]] : []), ["Watchdog", ["not active", "running", "expired, outputs off"][w.state] + (w.time ? ` (${(w.time / 10).toFixed(1)} s)` : "")]].flatMap(([a, b]) => [h("dt", null, a), h("dd", null, b)])),
      d.modbus.clients.length ? tableEl(["Client", "Connected since", ">Requests"], d.modbus.clients.map(c => [c.peer.replace("::ffff:", ""), new Date(c.since * 1000).toLocaleTimeString(), c.requests])) : h("p", { class: "muted", style: "margin-top:12px" }, "No TCP client is connected."));
    if (!d.image) return fill(map, h("p", { class: "muted" }, "The module bus is not running.")); const i = d.image, ai = i.in_first, ao = i.out_first, di = i.in_bits - ai, dq = i.out_bits - ao, rng = (a, n) => n ? `${rangeText(a, n)} (${hex(a)})` : "none";
    fill(map, tableEl(["Data", ">Size", "Registers", "Bits"], [["Analog inputs", `${ai / 16} words`, rng(0, ai / 16), ""], ["Digital inputs", `${di} bits`, rng(ai / 16, Math.ceil(di / 16)), rng(0, di)], ["Analog outputs", `${ao / 16} words`, rng(regAddr(1, 0), ao / 16), ""], ["Digital outputs", `${dq} bits`, rng(regAddr(1, ao / 16), Math.ceil(dq / 16)), rng(512, dq)]]),
      h("p", { class: "muted", style: "margin-top:12px" }, "Inputs start at 0, outputs at 512 (0x0200), for registers and for bits. Outputs can be written and read back there. As on a WAGO coupler, a write to address 0 also reaches the outputs."));
  });
  const R = [["0 to 255 (0x0000)", "Inputs", "FC 3, 4, 23"], ["512 to 767 (0x0200)", "Outputs, write and read back", "FC 3, 4, 6, 16, 22, 23"], ["0x6000 to 0x62FB", "Inputs from word 256 on", "FC 3, 4, 23"], ["0x7000 to 0x72FB", "Outputs from word 256 on", "FC 3, 4, 6, 16, 22, 23"], ["Bits 0 to 511", "Digital inputs", "FC 1, 2"], ["Bits 512 to 1023 (0x0200)", "Digital outputs, write and read back", "FC 1, 2, 5, 15"], ["Bits 0x8000, 0x9000", "Digital inputs and outputs from bit 512 on", "FC 1, 2, 5, 15"], ["0x1000 to 0x100B", "Watchdog: time, masks, trigger, status, stop, save", "FC 3, 6"], ["0x1020, 0x1021", "I/O LED error code and argument", "FC 3"], ["0x1022 to 0x1025", "Size in bits: analog out, analog in, digital out, digital in", "FC 3"], ["0x1028 to 0x102A", "Address source, statistics (9 words), number of connections", "FC 3"], ["0x1030, 0x1031", "Idle timeout in 0.1 s, MAC address (3 words)", "FC 3, 6"], ["0x2000 to 0x2008", "Constants for testing", "FC 3"], ["0x2010 to 0x2014", "Firmware, series 750, article number, version", "FC 3"], ["0x2020 to 0x2023", "Description texts", "FC 3"], ["0x2030 to 0x2033", "Module list; word 0 is the controller", "FC 3"], ["0x2040", "Restart the I/O with 0x55AA or 0xAA55", "FC 6"], ["0x3000 to 0x3004", "Front panel (not in WAGO's map): switch position, RUN/STOP, mode of the switch, RST button, mode of the LEDs", "FC 3; 0x3001 also FC 6"], ["0x3010 to 0x3016", "LED U1 to U7: 0 off, 1 green, 2 red, 3 orange, +4 blinks", "FC 3, 6, 16"]];
  el.append(panel("Register map", h("p", { class: "muted" }, "Follows WAGO's 750-341 coupler manual. FC 11 returns the event counter."), tableEl(["Address", "Meaning", "Functions"], R.map(r => [h("span", { class: "mono" }, r[0]), r[1], r[2]]))));
}

// ---------------- Modbus client
const FC = [[1, "1 Read coils"], [2, "2 Read discrete inputs"], [3, "3 Read holding registers"], [4, "4 Read input registers"], [5, "5 Write single coil"], [6, "6 Write single register"], [11, "11 Get event counter"], [15, "15 Write multiple coils"], [16, "16 Write multiple registers"], [22, "22 Mask write register"], [23, "23 Read/write multiple registers"]];
const parseNum = (s, what) => { const t = String(s).trim(), v = /^-?(0x[0-9a-f]+|\d+)$/i.test(t) ? (t[0] === "-" ? -Number(t.slice(1)) : Number(t)) : NaN; if (Number.isNaN(v)) throw new Error(`${what}: “${t}” is not a number`); return v; };
async function pClient(el) {
  const m = page; el.append(deviceSection(["modbus_tcp", "modbus_rtu"])); let serial = false; try { serial = (await api("settings")).serial; } catch (e) { toast(e.message, true); } if (m !== page) return;
  const v = Object.assign({ transport: "tcp", host: "127.0.0.1", port: 502, unit: 1, timeout: 1000, baud: 9600, parity: "E", stop: 1, fc: 3, addr: "0", count: 8, values: "0", waddr: "0", and_mask: "0xFFFF", or_mask: "0x0000", format: "u16", poll: 1000 }, store("client")); if (!serial) v.transport = "tcp";
  const i = {}, inp = (k, a) => i[k] = h("input", { value: v[k], ...a }), sel = (k, o) => i[k] = select(o, v[k]);
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Connection" }), tcp = h("fieldset", null, h("legend", null, "TCP"), h("div", { class: "row" }, field("Host name or IP address", inp("host", { style: "width:210px" })), field("Port", inp("port", { style: "width:90px" })), h("button", { type: "button", onclick: () => { i.host.value = "127.0.0.1"; i.port.value = 502; } }, "This controller"))),
    rtu = h("fieldset", { disabled: !serial }, h("legend", null, "RTU"), !serial && h("p", { class: "muted" }, "This controller has no serial port."), h("div", { class: "row" }, field("Baud rate", sel("baud", [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200])), field("Parity", sel("parity", [["E", "even"], ["N", "none"], ["O", "odd"]])), field("Stop bits", sel("stop", [1, 2]))), serial && h("p", { class: "muted" }, "Port X3. RS-232 or RS-485 is chosen under Setup."));
  const mode = t => { v.transport = t; tcp.hidden = t !== "tcp"; rtu.hidden = t !== "rtu" && serial; fill(seg, [["tcp", "Modbus TCP"], ["rtu", "Modbus RTU"]].map(([k, n]) => h("button", { type: "button", class: t === k ? "on" : "", "aria-pressed": String(t === k), disabled: k === "rtu" && !serial, title: k === "rtu" && !serial ? "No serial port on this controller" : null, onclick: () => mode(k) }, n))); };
  const args = h("div", { class: "row" }), out = h("div"), frames = h("div", { class: "frames mono" }), run = h("button", { class: "primary" }, "Send"), pollB = h("button", { type: "button" }, "Repeat"), scanB = h("button", { type: "button" }, "Find units"); let polling = null, count = 0, bad = 0;
  sel("fc", FC); sel("format", [["u16", "Unsigned 16 bit"], ["s16", "Signed 16 bit"], ["hex", "Hexadecimal"], ["bin", "Binary"], ["u32", "Unsigned 32 bit, high word first"], ["u32s", "Unsigned 32 bit, low word first"], ["s32", "Signed 32 bit, high word first"], ["f32", "Float 32 bit, high word first"], ["f32s", "Float 32 bit, low word first"], ["ascii", "Text"]]);
  inp("addr", { style: "width:110px" }); inp("count", { type: "number", min: 1, max: 2000, style: "width:100px" }); inp("values", { style: "width:260px" }); inp("waddr", { style: "width:110px" }); inp("and_mask", { style: "width:110px" }); inp("or_mask", { style: "width:110px" });
  const F = { addr: "Address (0 or 0x0000)", count: "Number", values: "Values, separated by spaces", waddr: "Write address", and_mask: "AND mask", or_mask: "OR mask" }, NEED = { 5: ["addr", "values"], 6: ["addr", "values"], 11: [], 15: ["addr", "values"], 16: ["addr", "values"], 22: ["addr", "and_mask", "or_mask"], 23: ["addr", "count", "waddr", "values"] };
  const fcChange = () => fill(args, (NEED[i.fc.value] || ["addr", "count"]).map(k => field(k === "addr" && i.fc.value === "23" ? "Read address" : F[k], i[k]))); i.fc.onchange = fcChange;
  const query = () => {
    for (const k in i) v[k] = i[k].value; store("client", v); const fc = +v.fc, need = NEED[fc] || ["addr", "count"], q = { transport: v.transport, unit: parseNum(v.unit, "Unit"), timeout: parseNum(v.timeout, "Timeout"), fc };
    if (v.transport === "tcp") Object.assign(q, { host: v.host, port: parseNum(v.port, "Port") }); else Object.assign(q, { baud: +v.baud, parity: v.parity, stop: +v.stop });
    for (const k of need) q[k] = k === "values" ? v.values.trim().split(/[\s,;]+/).map(x => /^(on|true)$/i.test(x) ? 1 : /^(off|false)$/i.test(x) ? 0 : parseNum(x, "Values")) : parseNum(v[k], F[k]); return q;
  };
  const fmt = (w, f) => {
    const n = f.includes("32") ? 2 : 1, r = [], b = new DataView(new ArrayBuffer(4)); if (f === "ascii") return [[0, w.flatMap(x => [x >> 8, x & 255]).map(c => c > 31 && c < 127 ? String.fromCharCode(c) : "·").join("")]];
    for (let k = 0; k + n <= w.length; k += n) { if (n === 2) { const s = f.endsWith("s"); b.setUint16(0, w[k + (s ? 1 : 0)]); b.setUint16(2, w[k + (s ? 0 : 1)]); } r.push([k, { u16: () => w[k], s16: () => w[k] << 16 >> 16, hex: () => hex(w[k]), bin: () => w[k].toString(2).padStart(16, "0").replace(/(.{4})(?=.)/g, "$1 "), u32: () => b.getUint32(0), s32: () => b.getInt32(0), f32: () => +b.getFloat32(0).toPrecision(7) }[f.replace(/(32)s$/, "$1")]()]); } return r;
  };
  let last; const show = (r, q) => {
    last = [r, q]; const base = q.addr || 0, st = r.exception ? badge("critical", `Exception ${r.exception}: ${r.exception_text}`) : r.error ? badge("critical", r.error) : badge("good", r.broadcast ? "Sent to all, no answer expected" : "Answer received");
    fill(out, h("div", { class: "row mid" }, st, h("span", { class: "muted" }, `${r.ms} ms`), polling && h("span", { class: "muted" }, `${count} requests, ${bad} failed`)),
      r.words && tableEl(["Address", "", "Value"], fmt(r.words, i.format.value).map(([k, x]) => [h("span", { class: "mono" }, String(base + k)), h("span", { class: "mono muted" }, hex(base + k)), h("b", { class: "mono" }, String(x))])),
      r.bits && h("div", { class: "chs" }, r.bits.map((b, k) => h("div", { class: "ch" }, h("span", { class: "mono" }, String(base + k)), h("b", null, h("span", { class: "dot" + (b ? " on" : "") }), b ? "1" : "0")))), r.events != null && h("p", null, `Events: ${r.events}, status: ${r.status}`));
  };
  i.format.onchange = () => last && show(...last);
  const once = async q => {
    count++; try { const r = await api("client", q); if (m !== page) return; if (r.exception || r.error) bad++; frames.prepend(h("div", null, h("span", { class: "muted" }, new Date().toLocaleTimeString() + " → "), r.tx, h("br"), h("span", { class: "muted" }, "\u00a0".repeat(9) + "← "), r.rx || "-")); while (frames.childElementCount > 50) frames.lastChild.remove(); show(r, q); }
    catch (e) { bad++; if (m === page) fill(out, h("div", { class: "row mid" }, badge("critical", e.message), polling && h("span", { class: "muted" }, `${count} requests, ${bad} failed`))); }
  };
  const stop = () => { clearTimeout(polling); polling = null; pollB.textContent = "Repeat"; pollB.className = ""; }; leave.push(stop);
  pollB.onclick = go(async () => {
    if (polling) return stop(); const q = query(), ms = Math.max(100, parseNum(i.poll.value, "Interval")); if (![1, 2, 3, 4, 11].includes(q.fc) && !await ask("Repeat a write?", "The same values are written again and again until you stop.", "Repeat", true)) return;
    count = bad = 0; pollB.textContent = "Stop"; pollB.className = "danger"; polling = 1; const loop = async () => { if (!polling || m !== page) return; await once(q); if (polling && m === page) polling = setTimeout(loop, ms); }; loop();
  });
  scanB.onclick = go(async () => { stop(); const q = { ...query(), fc: 3, addr: 0, count: 1, timeout: 200 }; delete q.values; const found = []; for (let u = 1; u <= 247 && m === page && scanB.isConnected; u++) { fill(out, h("p", null, `Trying unit ${u} of 247. Found: ${found.join(", ") || "none yet"}`)); try { await api("client", { ...q, unit: u }); found.push(u); } catch { } } fill(out, h("p", null, found.length ? "Units that answered: " + found.join(", ") : "No unit answered.")); });
  el.append(h("form", { class: "panel", onsubmit: ev => { ev.preventDefault(); run.disabled = true; Promise.resolve().then(() => once(query())).catch(e => toast(e.message, true)).finally(() => run.disabled = false); } }, h("h2", null, "Test client"), h("p", { class: "muted" }, "Sends single requests, to try a device out. For continuous operation add the device above."), h("div", { class: "row" }, seg), tcp, rtu, h("div", { class: "row" }, field("Unit", inp("unit", { style: "width:80px" })), field("Timeout in ms", inp("timeout", { style: "width:110px" })), field("Function", i.fc)), args,
    h("div", { class: "row" }, run, pollB, field("every (ms)", inp("poll", { style: "width:100px" })), scanB)), h("section", { class: "panel" }, h("div", { class: "row mid" }, h("h2", { style: "margin:0" }, "Answer"), h("span", { class: "grow" }), field("Show registers as", i.format)), out), panel("Frames", frames));
  mode(v.transport); fcChange();
}

// ---------------- MQTT
const TLS = [["off", "Not encrypted"], ["system", "Encrypted, public certificate"], ["own", "Encrypted, own certificate"], ["insecure", "Encrypted, certificate not checked"]];
const code = (...t) => h("pre", { class: "job" }, t.join("\n"));
function pMqtt(el) {
  const top = h("div"), form = h("div"), doc = h("div"); let d, built = false; const m = page; el.append(top, form, doc);
  const send = (q, ok) => go(async () => { const x = await api("mqtt", q); if (m !== page) return; d = x; built = false; draw(); }, ok);
  function draw() {
    const s = d.state, p = s.prefix || [d.config.base, d.node].filter(Boolean).join("/");
    fill(top, d.held && h("div", { class: "note warning" }, "The RUN/STOP switch is at STOP and holds MQTT back."), d.on && cannotWrite("mqtt", d.writer), h("section", { class: "panel" }, h("div", { class: "row mid" }, toggle(d.on, "Publish the I/O modules by MQTT", send({ on: !d.on }, d.on ? "Switched off" : "Switched on")), h("b", null, d.on ? "MQTT is on" : "MQTT is off"),
      d.on && !d.held && (s.connected ? badge("good", `Connected to ${d.config.host}`) : s.error ? badge("critical", s.error) : badge("", "Connecting")), h("span", { class: "grow" }), h("button", { onclick: go(async () => { d = await api("mqtt", { local: true, on: true }); built = false; draw(); const b = await api("broker"); if (!b.active || !b.enabled) toast("On the page MQTT broker: " + [!b.active && "start the broker", !b.enabled && "let it start with the controller"].filter(Boolean).join(" and ")); }) }, "Use the broker on this controller")),
      h("p", { class: "muted", style: "margin:0" }, d.on ? `${s.published || 0} messages published, ${s.received || 0} received, ${s.refused || 0} refused.` + (s.last_refused ? " Last refused: " + s.last_refused : "") + (s.sparkplug ? ` Sparkplug B: ${s.sparkplug.born ? `online as ${s.sparkplug.group}/${s.sparkplug.node}` : s.sparkplug.waiting ? "waiting for the primary host" : s.sparkplug.error || "connecting"}.` : "") : "When on, the controller publishes its modules and its own state to a broker, and other devices can set outputs.")));
    if (built) return; built = true; const c = d.config, inp = (k, a) => h("input", { value: c[k], ...a });
    const f = { host: inp("host", { style: "width:220px" }), port: inp("port", { type: "number", min: 1, max: 65535, style: "width:100px" }), tls: select(TLS, c.tls), user: inp("user", { autocomplete: "off" }), password: h("input", { type: "password", autocomplete: "new-password", placeholder: c.has_password ? "saved, leave empty to keep" : "" }), base: inp("base", { style: "width:170px" }), node: h("input", { value: c.node, placeholder: d.node, style: "width:190px" }), interval_ms: inp("interval_ms", { type: "number", min: 100, max: 60000, style: "width:110px" }), analog: select([["eng", "Real values (°C, mA, V)"], ["raw", "Raw numbers"]], c.analog), channels: h("input", { type: "checkbox", checked: c.channels }), write: h("input", { type: "checkbox", checked: c.write }), on_loss: select([["off", "go off"], ["hold", "keep their state"]], c.on_loss), loss_s: inp("loss_s", { type: "number", min: 2, max: 3600, style: "width:90px" }),
      json: h("input", { type: "checkbox", checked: c.json }), sparkplug: h("input", { type: "checkbox", checked: c.sparkplug }), sp_group: inp("sp_group", { style: "width:170px" }), sp_node: inp("sp_node", { placeholder: d.node, style: "width:190px" }), sp_host: inp("sp_host", { placeholder: "none", style: "width:170px" }) };
    const ca = h("textarea", { rows: 4, cols: 66, class: "mono", spellcheck: "false", placeholder: d.has_ca ? "A certificate is saved. Paste a new one to replace it." : "-----BEGIN CERTIFICATE-----" }), caBox = field("Certificate of the broker (PEM)", ca); f.tls.onchange = () => { caBox.hidden = f.tls.value !== "own"; if (f.tls.value !== "off" && f.port.value === "1883") f.port.value = 8883; if (f.tls.value === "off" && f.port.value === "8883") f.port.value = 1883; }; caBox.hidden = c.tls !== "own";
    const save = () => { const q = {}; for (const k in f) q[k] = f[k].type === "checkbox" ? f[k].checked : f[k].type === "number" ? +f[k].value : f[k].value; if (!q.password) delete q.password; if (ca.value.trim()) q.ca = ca.value; return q; };
    fill(form, h("div", { class: "cols" }, panel("Connection", h("div", { class: "row" }, field("Broker", f.host), field("Port", f.port), field("Encryption", f.tls)), caBox, h("div", { class: "row", style: "margin-top:12px" }, field("User", f.user), field("Password", f.password)), h("button", { class: "primary", onclick: ev => send(save(), "Saved")(ev) }, "Save")),
      panel("What is published", h("div", { class: "row" }, field("Topics start with", f.base), field("Node", f.node), field("Shortest interval (ms)", f.interval_ms)), h("div", { class: "row" }, field("Analog modules as", f.analog)), h("div", { class: "row mid" }, h("label", { class: "c" }, f.channels, "Also one topic for every channel")),
        h("div", { class: "row mid" }, h("label", { class: "c" }, f.write, "Other devices may set outputs")), h("div", { class: "row" }, field("When the broker is lost, outputs", f.on_loss), field("after (seconds)", f.loss_s)), h("button", { class: "primary", onclick: ev => send(save(), "Saved")(ev) }, "Save")),
      panel("Sparkplug B", h("p", { class: "muted" }, "For Ignition and other systems that find devices by themselves. The controller becomes an edge node and every module a device."), h("div", { class: "row mid" }, h("label", { class: "c" }, f.sparkplug, "Publish with Sparkplug B")), h("div", { class: "row" }, field("Group", f.sp_group), field("Edge node", f.sp_node), field("Primary host (optional)", f.sp_host)),
        h("div", { class: "row mid" }, h("label", { class: "c" }, f.json, "Also publish the normal topics described below")), h("button", { class: "primary", onclick: ev => send(save(), "Saved")(ev) }, "Save"))));
    const o = d.modules.find(x => x.outs), n = o ? o.pos : 1, v = o && o.type === "AO" ? "5.0" : "true";
    fill(doc, panel("How to use it", h("p", null, "Digital channels are true or false, analog channels are numbers. Values are JSON, are sent when they change, and are stored by the broker (retained), so a new subscriber gets them at once. The module is its position in the node, starting with 1."),
      h("h3", null, "Read"), table(["Topic", "Content"], [["status", "Is the controller online, can outputs be written, and if not, why"], ["health", "Overall health, processor, memory, storage, network and every check; every 30 seconds"], ["modules", "List of the modules: type, article, unit, number of inputs and outputs"], ["io", "All modules with all channels in one message"], ["modules/<module>", "One module"], ["modules/<module>/inputs/<channel>", "One input, only the value"], ["modules/<module>/outputs/<channel>", "One output, only the value"], ["panel", "RUN/STOP switch and USR LEDs"], ["panel/run, panel/switch, panel/leds/u1", "One of them, only the value"]].map(r => [h("span", { class: "mono" }, `${p}/${r[0]}`), r[1]])),
      h("h3", null, "Write"), table(["Topic", "Send"], [[`modules/${n}/outputs/1/set`, v], [`modules/${n}/set`, `{"outputs": {"1": ${v}}}`], ["io/set", `{"modules": {"${n}": {"outputs": {"1": ${v}}}}}`], ["panel/leds/u1/set", "green, red-blink, off (LEDs in remote mode)"], ["panel/run/set", "true or false (switch in remote mode)"], ["get", "status, health, modules, io or panel"]].map(r => [h("span", { class: "mono" }, `${p}/${r[0]}`), h("span", { class: "mono" }, r[1])])),
      h("p", { style: "margin-top:12px" }, "Every write and every “get” is answered on ", h("code", null, `${p}/reply`), " with ", h("code", null, '{"topic": …, "ok": true}'), " or ", h("code", null, '"ok": false'), " and the reason. Add an “id” to a JSON message and the answer carries it too. Send writes without “retain”: stored writes are ignored, so that an old command cannot switch an output later."),
      d.config.sparkplug && [h("h3", null, "Sparkplug B"), table(["Topic", "Content"], [["NBIRTH, NDATA, NDEATH", `spBv1.0/${d.config.sp_group}/…/${d.config.sp_node || d.node}`, "Controller: state, panel, health"], ["DBIRTH, DDATA, DDEATH", `spBv1.0/${d.config.sp_group}/…/${d.config.sp_node || d.node}/module${n}`, `Module ${n}: inputs/1, outputs/1 and so on`], ["DCMD", `spBv1.0/${d.config.sp_group}/DCMD/${d.config.sp_node || d.node}/module${n}`, `Sets outputs/1 to ${v}`], ["NCMD", `spBv1.0/${d.config.sp_group}/NCMD/${d.config.sp_node || d.node}`, "Node Control/Rebirth, panel/run, panel/leds/u1"]].map(r => [h("span", { class: "mono" }, r[1]), `${r[0]}. ${r[2]}`]))],
      h("h3", null, "Try it on a PC"), code(`mosquitto_sub -h ${location.hostname} -u USER -P PASSWORD -v -t '${p}/#'`, `mosquitto_pub -h ${location.hostname} -u USER -P PASSWORD -t '${p}/modules/${n}/outputs/1/set' -m ${v}`), h("p", { class: "muted" }, "This is for the broker on this controller. The complete description is in docs/MQTT.md of the project.")));
  }
  every(3000, async () => { const x = await api("mqtt"); if (m !== page) return; d = x; draw(); });
}

// ---------------- MQTT broker and test client
function pBroker(el) {
  const top = h("div"), m = page; let d, key = ""; el.append(top); testClient(el);
  const act = (a, q, ok) => go(async () => { const x = await api("broker/" + a, q); if (m !== page) return; d = x; draw(true); }, ok);
  function draw(force) {
    const k = JSON.stringify(d); if (k === key && !force) return; if (!force && top.contains(document.activeElement) && /INPUT|SELECT/.test(document.activeElement.tagName)) return; key = k;
    const c = d.config, chk = k => h("input", { type: "checkbox", checked: c[k] }), f = { plain: chk("plain"), tls: chk("tls"), plain_local: select([["", "from the network"], ["1", "from this controller only"]], c.plain_local ? "1" : ""), anonymous: chk("anonymous") }, name = h("input", { autocomplete: "off", style: "width:170px" }), pw = h("input", { type: "password", autocomplete: "new-password", style: "width:190px" }), crt = d.certificate;
    const save = async ev => { if (f.anonymous.checked && !c.anonymous && !await ask("Allow access without a password?", "Every device in the network can then read all messages and, if MQTT may write, switch your outputs.", "Allow", true)) return; act("config", { plain: f.plain.checked, tls: f.tls.checked, plain_local: !!f.plain_local.value, anonymous: f.anonymous.checked }, "Saved")(ev); };
    fill(top, h("section", { class: "panel" }, h("div", { class: "row mid", style: "margin:0" }, h("b", null, "Mosquitto"), d.active ? badge("good", "Running") : d.held ? badge("warning", "Held back, RUN/STOP switch at STOP") : badge("", "Stopped"), d.active && h("span", { class: "muted" }, `${d.connections} connection${d.connections === 1 ? "" : "s"}`), h("span", { class: "grow" }), toggle(d.enabled, "Start with the controller", act("service", { action: d.enabled ? "disable" : "enable" }, "Saved")), "Start with the controller",
      d.active ? [h("button", { onclick: act("service", { action: "start" }, "Restarted") }, "Restart"), h("button", { class: "danger", onclick: act("service", { action: "stop" }, "Stopped") }, "Stop")] : h("button", { class: "primary", onclick: act("service", { action: "start" }, "Started") }, "Start"))),
      h("div", { class: "cols" }, panel("Ports and access", h("div", { class: "row mid" }, h("label", { class: "c" }, f.plain, "Port 1883, not encrypted,"), f.plain_local), h("div", { class: "row mid" }, h("label", { class: "c" }, f.tls, "Port 8883, encrypted (TLS)")), h("div", { class: "row mid" }, h("label", { class: "c" }, f.anonymous, "Allow access without user and password")), h("button", { class: "primary", onclick: save }, "Save"),
        h("h3", null, "Certificate for port 8883"), crt ? [h("p", { class: "muted" }, `Self-signed, valid until ${crt.until}, for ${crt.names.join(", ")}.`), crt.missing.length > 0 && h("div", { class: "note warning" }, `The controller now also has the address ${crt.missing.join(", ")}. Make a new certificate and give it to the clients.`)] : h("p", { class: "muted" }, "It is made when port 8883 is switched on."),
        h("div", { class: "row" }, crt && h("a", { class: "button", href: "/api/broker/cert" }, "Download for clients"), crt && h("button", { onclick: act("certificate", {}, "New certificate made. Clients need it now.") }, "Make a new one"))),
      panel("Users", d.users.length ? table(["Name", ""], d.users.map(u => [u, h("button", { class: "small danger", onclick: async ev => { if (await ask(`Delete user ${u}?`, "Devices that use this account can no longer connect.", "Delete", true)) act("user_delete", { name: u }, "Deleted")(ev); } }, "Delete")])) : h("p", { class: "muted" }, c.anonymous ? "No users. Everybody can connect." : "No users yet, so nobody can connect. Add one."),
        h("form", { class: "row", style: "margin-top:14px", onsubmit: ev => { ev.preventDefault(); act("user", { name: name.value, password: pw.value }, "User saved")(); } }, field("Name", name), field("Password (8 characters or more)", pw), h("button", { class: "primary" }, "Add or change")))));
  }
  every(4000, async () => { const x = await api("broker"); if (m !== page) return; d = x; draw(); });
}
function testClient(el) {
  const v = Object.assign({ host: "127.0.0.1", port: 1883, tls: "off", user: "" }, store("mqtt")), i = { host: h("input", { value: v.host, style: "width:190px" }), port: h("input", { type: "number", min: 1, max: 65535, value: v.port, style: "width:100px" }), tls: select([["off", "Not encrypted (1883)"], ["own", "Encrypted (8883), this broker's certificate"], ["system", "Encrypted (8883), public certificate"], ["insecure", "Encrypted (8883), certificate not checked"]], v.tls), user: h("input", { value: v.user, autocomplete: "off", style: "width:150px" }), pw: h("input", { type: "password", autocomplete: "new-password", style: "width:150px" }) };
  i.tls.onchange = () => i.port.value = i.tls.value === "off" ? 1883 : 8883;
  const state = h("span", null, badge("", "Not connected")), con = h("button", { class: "primary" }, "Connect"), subs = h("div", { class: "row mid" }), msgs = h("div", { class: "msgs" }), qos = () => select([0, 1, 2], 0), st = h("input", { value: "#", style: "width:260px" }), sq = qos(), pt = h("input", { style: "width:260px" }), pp = h("input", { style: "width:260px" }), pq = qos(), ret = h("input", { type: "checkbox" }), work = h("fieldset", { disabled: true, style: "border:0;padding:0;margin:0" }), pause = h("input", { type: "checkbox" }); let ws, on = false, last = {};
  const send = q => ws && ws.readyState === 1 ? ws.send(JSON.stringify(q)) : toast("Connect first", true);
  const show = (s, t) => { on = s; fill(state, badge(s ? "good" : t && !/^Disc/.test(t) ? "critical" : "", t || "Not connected")); con.textContent = s ? "Disconnect" : "Connect"; con.className = s ? "" : "primary"; con.disabled = false; work.disabled = !s; if (!s) fill(subs); };
  const add = d => { if (pause.checked) return; const key = d.topic; msgs.prepend(h("div", { class: "msg" }, h("div", null, h("b", { class: "mono" }, d.topic), h("span", { class: "muted" }, ` ${new Date().toLocaleTimeString()}, QoS ${d.qos}${d.retain ? ", retained" : ""}`)), h("div", { class: "mono" }, d.payload || "(empty)"))); last[key] = d.payload; while (msgs.childElementCount > 200) msgs.lastChild.remove(); };
  const on_ = d => { if (d.lost) toast(`${d.lost} messages were skipped, too many at once`, true); if (d.t === "msg") add(d); else if (d.t === "state") show(d.on, d.text); else if (d.t === "error") { toast(d.text, true); if (!on) show(false, d.text); } else if (d.t === "sent") toast("Sent"); else if (d.t === "unsub") { for (const e of [...subs.children]) if (e.dataset.t === d.topic) e.remove(); } else if (d.t === "sub" && ![...subs.children].some(e => e.dataset.t === d.topic)) subs.append(h("span", { class: "badge", "data-t": d.topic }, h("span", { class: "mono" }, d.topic), h("button", { type: "button", class: "small", "aria-label": "Stop " + d.topic, onclick: () => send({ op: "unsub", topic: d.topic }) }, "×"))); };
  const connect = () => {
    if (on) return send({ op: "disconnect" }); con.disabled = true; fill(state, badge("", "Connecting")); store("mqtt", { host: i.host.value, port: +i.port.value, tls: i.tls.value, user: i.user.value });
    const q = { op: "connect", host: i.host.value, port: +i.port.value, tls: i.tls.value, user: i.user.value, password: i.pw.value }; if (ws && ws.readyState === 1) return send(q);
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/mqtt/client`); ws.onopen = () => send(q); ws.onmessage = e => on_(JSON.parse(e.data)); ws.onclose = () => show(false, "Connection to the controller closed");
  };
  leave.push(() => { if (ws) { ws.onclose = null; ws.close(); } });
  fill(work, h("div", { class: "cols" }, h("form", { onsubmit: ev => { ev.preventDefault(); send({ op: "sub", topic: st.value, qos: +sq.value }); } }, h("h3", null, "Subscribe"), h("div", { class: "row" }, field("Topic (# = everything)", st), field("QoS", sq), h("button", null, "Subscribe")), subs),
    h("form", { onsubmit: ev => { ev.preventDefault(); send({ op: "pub", topic: pt.value, payload: pp.value, qos: +pq.value, retain: ret.checked }); } }, h("h3", null, "Publish"), h("div", { class: "row" }, field("Topic", pt), field("QoS", pq)), h("div", { class: "row" }, field("Message", pp), h("label", { class: "c" }, ret, "Retain"), h("button", null, "Publish")))));
  el.append(h("section", { class: "panel" }, h("h2", null, "Test client"), h("p", { class: "muted" }, "Runs on the controller and can reach any broker the controller can reach, including its own."), h("form", { class: "row", onsubmit: ev => { ev.preventDefault(); connect(); } }, field("Broker", i.host), field("Encryption", i.tls), field("Port", i.port), field("User", i.user), field("Password", i.pw), con, state), work,
    h("div", { class: "row mid" }, h("h3", { style: "margin:0" }, "Messages"), h("span", { class: "grow" }), h("label", { class: "c" }, pause, "Pause"), h("button", { type: "button", class: "small", onclick: () => fill(msgs) }, "Clear")), msgs));
}

// ---------------- logs
const PRIO = ["emergency", "alert", "critical", "error", "warning", "notice", "info", "debug"];
function pLogs(el) {
  const body = h("tbody"), search = h("input", { placeholder: "Search", type: "search" }), pr = select([[7, "Everything"], [6, "Info and above"], [4, "Warnings and errors"], [3, "Errors only"]], 7), unit = select([["", "All services"]], ""), since = select([["", "Any time"], ["1h", "Last hour"], ["24h", "Last 24 hours"], ["7d", "Last 7 days"]], ""), n = select([100, 200, 500, 1000], 200), live = h("input", { type: "checkbox", checked: true }), set = h("div"), sys = h("div"); let cursor = "", m = page;
  const q = o => new URLSearchParams({ priority: pr.value, unit: unit.value, since: since.value, search: search.value, lines: n.value, ...o });
  const row = e => h("tr", null, h("td", null, new Date(e.t).toLocaleString()), h("td", null, badge(e.p < 4 ? "critical" : e.p === 4 ? "warning" : "", PRIO[e.p])), h("td", null, e.who), h("td", null, e.m));
  const load = async () => { const r = await api("logs?" + q()); if (m !== page) return; cursor = r.length ? r[r.length - 1].c : ""; fill(body, r.length ? r.reverse().map(row) : h("tr", null, h("td", { colspan: 4 }, "No entries match."))); };
  for (const e of [pr, unit, since, n]) e.onchange = go(load); let t; search.oninput = () => { clearTimeout(t); t = setTimeout(go(load), 400); };
  const conf = d => { const days = h("input", { type: "number", min: 0, max: 3650, value: d.days || "", placeholder: "no limit", style: "width:120px" }), mb = h("input", { type: "number", min: 16, max: 2000, value: d.megabytes || "", placeholder: "no limit", style: "width:120px" }); fill(set, h("p", null, `Logs use ${d.used} now.`), h("form", { class: "row", onsubmit: ev => { ev.preventDefault(); go(async () => conf(await api("logs/settings", { days: +days.value || 0, megabytes: +mb.value || 0 })), "Saved, older entries are deleted")(); } }, field("Delete entries older than (days)", days), field("Largest size (MB)", mb), h("button", { class: "primary" }, "Save"))); };
  const clear = go(async () => {
    const f = { priority: pr.value, unit: unit.value, since: since.value, search: search.value }, n = (await api("logs/count?" + new URLSearchParams(f))).count; if (!n) return toast("No entries match, nothing to delete");
    const all = f.priority === "7" && !f.unit && !f.since && !f.search, text = e => e.selectedOptions[0].textContent;
    const what = [f.priority !== "7" && text(pr), f.unit && "service " + text(unit), f.since && text(since).toLowerCase(), f.search && `containing “${f.search}”`].filter(Boolean).join(", ");
    if (!await ask("Delete log entries", (all ? `This deletes the whole log, ${n} entries.` : `This deletes ${n} entries: ${what}. All other entries stay.`) + " Entries that match but are not in the list, because it is limited, are deleted too. This cannot be undone.", `Delete ${n} entries`, true)) return;
    toast("Deleting. With a large log this takes some minutes."); const r = await api("logs/clear", f); if (m !== page) return; toast(`${r.deleted} entries deleted`); await load(); conf(await api("logs/settings"));
  });
  let sd, sbuilt = false; const sdraw = () => {
    const s = sd.state, c = sd.config, send = (q, ok) => go(async () => { const x = await api("logs/syslog", q); if (m !== page) return; sd = x; sbuilt = false; sdraw(); }, ok);
    if (!sbuilt) {
      sbuilt = true; const inp = (k, a) => h("input", { value: c[k], ...a }), f = { host: inp("host", { style: "width:220px", placeholder: "name or address" }), transport: select([["udp", "UDP"], ["tcp", "TCP"], ["tls", "TCP with TLS"]], c.transport), port: inp("port", { type: "number", min: 1, max: 65535, style: "width:100px" }), format: select([["rfc5424", "RFC 5424 (current)"], ["rfc3164", "RFC 3164 (older servers)"]], c.format), priority: select([[7, "Everything"], [6, "Info and above"], [5, "Notices and above"], [4, "Warnings and errors"], [3, "Errors only"]], c.priority), tls: select(TLS.filter(x => x[0] !== "off"), c.tls) };
      const ca = h("textarea", { rows: 4, cols: 66, class: "mono", spellcheck: "false", placeholder: sd.has_ca ? "A certificate is saved. Paste a new one to replace it." : "-----BEGIN CERTIFICATE-----" }), tlsBox = field("Check the server with", f.tls), caBox = field("Certificate of the server (PEM)", ca), vis = () => { tlsBox.hidden = f.transport.value !== "tls"; caBox.hidden = tlsBox.hidden || f.tls.value !== "own"; }; vis();
      f.tls.onchange = vis; f.transport.onchange = () => { vis(); if (["514", "6514"].includes(f.port.value)) f.port.value = f.transport.value === "tls" ? 6514 : 514; };
      const save = () => ({ host: f.host.value, port: +f.port.value, transport: f.transport.value, tls: f.tls.value, format: f.format.value, priority: +f.priority.value, ...(ca.value.trim() && { ca: ca.value }) }), state = h("div", { class: "row mid" });
      fill(sys, state, h("div", { class: "row" }, field("Server", f.host), field("Send by", f.transport), field("Port", f.port), tlsBox), caBox, h("div", { class: "row" }, field("What is sent", f.priority), field("Format", f.format), h("button", { class: "primary", onclick: ev => send(save(), "Saved")(ev) }, "Save"))); sdraw.save = save; sdraw.state = state;
    }
    fill(sdraw.state, toggle(sd.on, "Send the log to a syslog server", ev => send({ ...sdraw.save(), on: !sd.on }, sd.on ? "Switched off" : "Switched on")(ev)), h("b", null, sd.on ? "Sending is on" : "Sending is off"),
      sd.on && (s.connected ? badge("good", c.transport === "udp" ? `Sending to ${c.host}` : `Connected to ${c.host}`) : s.error ? badge("critical", s.error) : badge("", "Connecting")), sd.on && h("span", { class: "muted" }, `${s.sent || 0} ${s.sent === 1 ? "entry" : "entries"} sent` + (c.transport === "udp" ? ". UDP does not report whether they arrive." : "")), h("span", { class: "grow" }), sd.on && h("button", { onclick: go(() => api("logs/syslog/test", {}), "Test message written to the log and sent") }, "Send test message"));
  };
  every(4000, async () => { const x = await api("logs/syslog"); if (m !== page) return; sd = x; sdraw(); });
  el.append(h("div", { class: "cols" }, panel("How much is kept", set), panel("Syslog server", sys)), h("section", { class: "panel" }, h("div", { class: "row mid" }, search, pr, unit, since, n, h("label", { class: "c" }, live, "Live"), h("span", { class: "grow" }), h("a", { class: "button", href: "/api/logs/file" }, "Download all"), h("button", { class: "danger", title: "Deletes the entries that the filter selects", onclick: clear }, "Clear")), h("div", { class: "logbox" }, h("table", { class: "log" }, h("thead", null, h("tr", null, ["Time", "Level", "Source", "Message"].map(x => h("th", null, x)))), body))));
  go(async () => { const d = await api("logs/settings"); if (m !== page) return; conf(d); d.units.forEach(u => unit.append(h("option", { value: u }, u.replace(/\.service$/, "")))); })();
  let first = true; every(4000, async () => { if (first) { first = false; return load(); } if (!live.checked || !cursor) return; const r = await api("logs?" + q({ after: cursor })); if (r.length && m === page) { cursor = r[r.length - 1].c; body.prepend(...r.reverse().map(row)); while (body.childElementCount > 2000) body.lastChild.remove(); } });
}

// ---------------- storage
function pStorage(el) {
  const disks = h("div"), use = h("div", null, h("p", { class: "muted" }, "Adding up folders. This takes a few seconds.")), copy = h("div"); let d, built = "", proof = "", m = page;
  el.append(disks, filesPanel(), panel("What uses the space", use), panel("Copy to the internal flash", copy));
  const show = () => {
    fill(disks, h("div", { class: "cols" }, d.disks.map(k => h("section", { class: "panel" }, h("div", { class: "row mid" }, h("h2", { style: "margin:0" }, `${k.title}, ${size(k.size)}`), k.root && badge("good", "Started from here")), k.used !== undefined && h("div", { style: "margin-bottom:14px" }, fillBar(k.used, k.used + k.free), h("div", { class: "muted" }, `${size(k.used)} used, ${size(k.free)} free` + (k.root ? "" : ". Not in use by Debian, only read."))),
      tableEl(["Partition", ">Size", ">Used", "Contents"], k.parts.map(p => [p.name, size(p.size), p.used === undefined ? "" : (p.used / (p.used + p.free) * 100).toFixed(0) + " %", p.purpose || p.label || p.fs || ""])), k.wear && h("p", { class: "muted", style: "margin-top:10px" }, `Wear: ${k.wear > 10 ? "past its rated life" : `up to ${k.wear * 10} % of its rated life used`}${k.spare ? `, spare blocks ${k.spare}` : ""}.`)))));
    const key = JSON.stringify([d.job, d.backup.state, d.can_copy]); if (key === built && d.backup.state !== "running") return; if (copy.contains(document.activeElement) && built && key === built) return; built = key;
    if (!d.can_copy) return fill(copy, h("p", null, d.boot.name === "Internal flash" ? "Debian already runs from the internal flash." : "This works only while Debian runs from the SD card."));
    const log = d.job.lines.length > 0 && h("pre", { class: "job", role: "log" }, d.job.lines.join("\n")); if (d.job.state === "running") return fill(copy, h("p", null, h("b", null, "Copying. Do not switch the controller off."), " This takes about ten minutes. You can leave this page."), log);
    const b = d.backup, dl = b.state === "running" ? badge("warning", `Download running: ${(b.done / b.size * 100).toFixed(0)} %`) : b.state === "done" ? badge("good", "Download finished") : b.state === "failed" ? badge("critical", "Download was interrupted, start again") : null;
    const pf = h("textarea", { rows: 2, cols: 66, class: "mono", spellcheck: "false", placeholder: "64-digit checksum", value: proof, oninput: ev => proof = ev.target.value }), file = h("input", { type: "file", onchange: async ev => { const f = ev.target.files[0]; if (f && f.size < 20000) { pf.value = proof = await f.text(); } else if (f) toast("Choose the small SHA256SUMS file, not the image", true); } }), text = h("input", { placeholder: d.phrase, autocomplete: "off", style: "width:290px" });
    fill(copy, d.job.state === "done" && h("div", { class: "note" }, h("b", null, "Copied."), " Shut the controller down, take the SD card out and switch it on again. With the card inserted it keeps starting from the card."), d.job.state === "failed" && h("div", { class: "note critical" }, "The copy failed. The last line below says why."), log,
      h("p", null, "The controller can then start without an SD card. The data partition “home1” is erased and Debian is written there. WAGO's bootloader and system partitions stay, but the boot entry is changed so that Debian starts instead."),
      h("h3", null, "1. Back up the internal flash"), h("div", { class: "row mid" }, h("a", { class: "button", href: "/api/storage/backup" }, "Download backup (3.9 GB)"), dl), h("p", { class: "muted" }, "Already made one with backup.sh? Then choose its SHA256SUMS file in step 2."),
      h("h3", null, "2. Prove that the backup is good"), h("p", null, "Work out the checksum of the downloaded file on your PC and paste it. Linux and macOS: ", h("code", null, "shasum -a 256 file"), ". Windows: ", h("code", null, "certutil -hashfile file SHA256"), "."), h("div", { class: "row" }, field("Checksum", pf), field("or SHA256SUMS file", file)),
      h("h3", null, "3. Confirm"), h("div", { class: "row" }, field(`Type ${d.phrase}`, text), h("button", { class: "danger", onclick: go(async () => { await api("storage/copy", { confirm: text.value, proof }); await load(); }) }, "Copy to internal flash")));
  };
  const load = async () => { const x = await api("storage"); if (m !== page) return; d = x; show(); }; every(3000, load);
  go(async () => { const f = await api("storage/folders"), max = Math.max(...f.map(x => x.bytes)); if (m === page) fill(use, tableEl(["Folder", "", ">Size", ""], f.map(x => [x.name, h("span", { class: "mono muted" }, x.path), size(x.bytes), h("div", { class: "bar", style: "min-width:120px;margin-top:6px" }, h("i", { style: `width:${x.bytes / max * 100}%` }))]))); })();
}

// ---------------- shell
const script = src => new Promise((ok, no) => { if ($(`script[src="${src}"]`)) return ok(); const s = h("script", { src, onload: ok }); s.onerror = () => { s.remove(); no(new Error("Could not load the terminal")); }; document.head.append(s); });
async function pShell(el, head) {
  const m = page, box = h("div", { id: "term" }), state = h("span"), again = h("button", { hidden: true, onclick: () => route() }, "Connect again"); head.append(state, h("span", { class: "grow" }), again); el.append(box);
  if (!S.secure) el.append(h("p", { class: "muted", style: "margin-top:10px" }, "This connection is not encrypted. Encryption can be switched on under Setup."));
  try { await script("/static/xterm/xterm.js"); await script("/static/xterm/addon-fit.js"); } catch (e) { return toast(e.message, true); } if (m !== page) return;
  const t = new Terminal({ fontSize: 14, fontFamily: 'ui-monospace, "Cascadia Mono", Menlo, Consolas, monospace', cursorBlink: true, scrollback: 5000, theme: { background: "#101312", foreground: "#e6eae8" } }), fit = new FitAddon.FitAddon(); t.loadAddon(fit); t.open(box); fit.fit();
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/shell`), enc = new TextEncoder(); ws.binaryType = "arraybuffer"; const dim = () => ws.readyState === 1 && ws.send(JSON.stringify({ rows: t.rows, cols: t.cols }));
  ws.onopen = () => { fill(state, badge("good", "Connected")); dim(); t.focus(); }; ws.onmessage = e => t.write(new Uint8Array(e.data)); ws.onclose = () => { fill(state, badge("", "Closed")); again.hidden = false; }; t.onData(d => { if (ws.readyState !== 1) return; const b = enc.encode(d); for (let i = 0; i < b.length; i += 4096) ws.send(b.slice(i, i + 4096)); });
  const ro = new ResizeObserver(() => { fit.fit(); dim(); }); ro.observe(box); leave.push(() => { ro.disconnect(); ws.close(); t.dispose(); });
}

// ---------------- setup
async function pSetup(el) {
  const m = page; let d, zones; try { [d, zones] = await Promise.all([api("settings"), api("timezones")]); } catch (e) { return toast(e.message, true); } if (m !== page) return;
  const cols = h("div", { class: "mason" }); el.append(cols); const save = (fn, ok) => h("button", { class: "primary", onclick: go(fn, ok === undefined ? "Saved" : ok) }, "Save");
  const name = h("input", { value: d.name, maxlength: 60, placeholder: "Company or machine" }), host = h("input", { value: d.hostname, maxlength: 63 }); cols.append(panel("Name", h("div", { class: "row" }, field("Shown on these pages", name), field("Host name in the network", host), save(async () => { await api("settings/general", { name: name.value, hostname: host.value }); await start(); }))));
  const prev = h("div", { style: "width:220px" }, logo()), file = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/svg+xml", hidden: true, onchange: go(async ev => { const f = file.files[0]; if (!f) return; await api("logo", f); S.logoRev = Date.now(); await start(); toast("Logo saved"); }) });
  cols.append(panel("Logo", h("div", { class: "row mid" }, prev, h("button", { onclick: () => file.click() }, "Choose picture"), file, d.logo && h("button", { onclick: go(async () => { await api("logo", undefined, "DELETE"); S.logoRev = Date.now(); await start(); }) }, "Back to the WAGO logo")), h("p", { class: "muted" }, "PNG, JPEG, WebP or SVG, up to 1 MB. WAGO and its logo are trademarks of WAGO.")));
  const zone = h("input", { value: d.timezone, list: "zones" }), ntp = h("input", { type: "checkbox", checked: d.ntp }), srv = h("input", { value: d.ntp_servers, placeholder: "Debian's servers" }); cols.append(panel("Time", h("datalist", { id: "zones" }, zones.map(z => h("option", { value: z }))), h("div", { class: "row" }, field("Time zone", zone), field("Time servers", srv)), h("div", { class: "row mid" }, h("label", { class: "c" }, ntp, "Set the clock from the network"), save(async () => { const on = ntp.checked; await api("settings/time", { timezone: zone.value, ntp: on, ntp_servers: srv.value, now: on ? undefined : Date.now() / 1000 }); })), h("p", { class: "muted" }, "When this is off, Save sets the clock to the time of this browser.")));
  const net = d.network.map(n => { const o = { dhcp: select([["1", "Automatic (DHCP)"], ["", "Fixed address"]], n.dhcp ? "1" : ""), address: h("input", { value: n.address, placeholder: "192.168.1.17/24", style: "width:170px" }), gateway: h("input", { value: n.gateway, placeholder: "none", style: "width:150px" }), dns: h("input", { value: n.dns, placeholder: "none", style: "width:170px" }) }, f = h("div", { class: "row" }, field("Address / prefix", o.address), field("Gateway", o.gateway), field("DNS servers", o.dns)); o.dhcp.onchange = () => f.hidden = !!o.dhcp.value; o.dhcp.onchange(); o.el = h("fieldset", null, h("legend", null, "Port X" + n.port), h("div", { class: "row" }, field("Address", o.dhcp)), f); return o; });
  const wait = h("div"); cols.append(panel("Network", d.pending && h("div", { class: "note warning" }, "A network change is waiting for confirmation."), net.map(n => n.el), h("div", { class: "row mid" }, save(async () => {
    const q = {}; net.forEach((n, i) => q[i + 1] = { dhcp: !!n.dhcp.value, address: n.address.value.trim(), gateway: n.gateway.value.trim(), dns: n.dns.value.trim() }); const r = await api("network", q); if (!r.changed) return toast("Nothing changed");
    const keep = () => api("network/confirm", { token: r.token }), end = Date.now() + r.seconds * 1000, left = h("b"); fill(wait, h("div", { class: "note warning" }, "The new settings are active for a trial. They are undone in ", left, " unless you confirm.", h("div", { class: "row mid", style: "margin:10px 0 0" }, h("button", { onclick: go(async () => { await keep(); clearInterval(t); fill(wait); }, "The new settings are kept") }, "Keep them"), r.addresses.map(a => h("a", { href: `${location.protocol}//${a}/#confirm=${r.token}` }, `Open ${a} and keep them`)))));
    const tick = () => { const s = Math.max(0, Math.round((end - Date.now()) / 1000)); left.textContent = s + " s"; if (!s) { clearInterval(t); fill(wait); toast("The old network settings are back"); } }, t = setInterval(tick, 1000); tick();
  }, null)), wait));
  const ser = select([["rs232", "RS-232"], ["rs485", "RS-485"]], d.serial_mode); cols.append(panel("Serial port X3", h("fieldset", { disabled: !d.serial, style: "border:0;padding:0" }, h("div", { class: "row" }, field("Mode", ser), save(() => api("settings/serial", { mode: ser.value })))), !d.serial && h("p", { class: "muted" }, "This controller has no serial port.")));
  const parts = Object.entries(d.parts).map(([k, v]) => [k, h("input", { value: v, maxlength: 12, style: "width:110px" })]); cols.append(panel("Labels of digital modules", h("p", { class: "muted" }, "Digital modules report only their size. These article numbers are shown for them on the I/O page."), h("div", { class: "row" }, parts.map(([k, i]) => field(k.replace(/^(DI|DO)/, "$1 ") + " channels", i)), save(() => api("settings/parts", Object.fromEntries(parts.map(([k, i]) => [k, i.value])))))));
  const old = h("input", { type: "password", autocomplete: "current-password" }), n1 = h("input", { type: "password", autocomplete: "new-password" }), n2 = h("input", { type: "password", autocomplete: "new-password" }); cols.append(panel("Password for these pages", h("div", { class: "row" }, field("Current", old), field("New (10 characters or more)", n1), field("New again", n2), save(async () => { if (n1.value !== n2.value) throw new Error("The two new passwords differ"); await api("password", { old: old.value, new: n1.value }); old.value = n1.value = n2.value = ""; }, "Password changed, other browsers are logged out"))));
  const enc = toggle(d.https, "Encrypted pages", go(async () => { await api("settings/https", { on: !d.https }); route(); })); cols.append(panel("Encryption", h("div", { class: "row mid" }, enc, h("span", null, "Offer the pages on port 443 as well (HTTPS)"), d.https && !S.secure && h("a", { href: "https://" + location.hostname }, "Open")), h("p", { class: "muted" }, "The controller signs its own certificate, so the browser shows a warning the first time.")));
  const power = (a, t, x) => h("button", { class: "danger", onclick: go(async () => { if (await ask(t + "?", x, t, true)) { await api("power", { action: a }); toast(a === "reboot" ? "Restarting. This takes about a minute." : "Shutting down"); } }) }, t); cols.append(panel("Power", h("p", null, "All outputs go off."), h("div", { class: "row" }, power("reboot", "Restart", "The controller and its outputs are off for about a minute."), power("poweroff", "Shut down", "Afterwards the controller starts only when its supply is switched off and on."))));
}
start();
