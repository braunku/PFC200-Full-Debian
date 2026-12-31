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
  logs: '<path d="M6 3h9l4 4v14H6zM9 11h7M9 15h7"/>', storage: '<path d="M7 3h8l4 4v14H5V5zM9 3v5M12 3v5M15 4v4"/>', shell: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M12 15h5"/>',
  setup: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
};
const PAGES = { status: ["Status", pStatus], io: ["I/O modules", pIo], server: ["Modbus server", pServer], client: ["Modbus client", pClient], logs: ["Logs", pLogs], storage: ["Storage", pStorage], shell: ["Shell", pShell], setup: ["Setup", pSetup] };
const S = { state: "" }; let leave = [], page = 0;
const logo = () => h("div", { class: "logo" }, h("img", { src: "/api/logo?" + (S.logoRev || 0), alt: S.name || "Logo" }));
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
  el.append(tiles, h("section", { class: "panel" }, h("div", { class: "row mid" }, h("h2", { style: "margin:0" }, "Utilisation"), h("span", { class: "grow" }), seg, tb), chart), h("div", { class: "cols" }, panel("Health", checks), panel("Open ports", ports), panel("Controller", info)));
  const tile = (k, v, s, c) => h("div", { class: "tile" }, h("div", { class: "k" }, k), h("div", { class: "v " + (c || "") }, v), h("div", { class: "s" }, s));
  every(5000, async () => {
    const d = await api("status"); S.bootName = d.boot.name; await load(); draw();
    const worst = ["critical", "warning"].find(x => d.health.some(i => i.state === x)) || "good", open = d.ports.filter(p => !p.local);
    fill(tiles, tile("Overall health", WORD[worst], worst === "good" ? "all checks passed" : d.health.filter(i => i.state !== "good").map(i => i.name).join(", "), worst), tile("Open ports", String(open.length), "reachable from the network"),
      tile("Processor", d.now[0].toFixed(0) + " %", "load " + d.load[0].toFixed(2)), tile("Memory", d.now[1].toFixed(0) + " %", `${size(d.memory.used)} of ${size(d.memory.total)}`), tile(d.boot.name, d.now[2].toFixed(0) + " %", `${size(d.disk.used)} of ${size(d.disk.total)}`), tile("Running for", span(d.uptime), new Date(d.time * 1000).toLocaleString()));
    fill(checks, tableEl(["Check", "State", "Details"], d.health.map(i => [i.name, badge(i.state), i.text])));
    fill(ports, tableEl(["Port", "Program", "Reachable from"], d.ports.map(p => [`${p.port}/${p.proto}`, p.program, p.local ? h("span", { class: "muted" }, "this controller only") : "network"])));
    fill(info, h("dl", { class: "dl" }, [["Model", d.model], ["System", d.os], ["Kernel", d.kernel], ["Started from", `${d.boot.name} (${d.boot.device})`], ...d.links.map(l => ["Port " + l.name, l.up ? `${l.addresses.join(", ") || "no address"}, ${l.speed} Mbit/s` : "no cable"]), ["MAC address", d.links.map(l => l.mac).join(", ")]].flatMap(([a, b]) => [h("dt", null, a), h("dd", null, b)])));
  });
}

// ---------------- I/O modules
const LED8 = [35.5, 73.5].flatMap(x => [129.5, 148, 167.5, 185.5].map(y => [x, y])), LED16 = [121, 143.5, 165.5, 188, 212, 234.5, 256, 279.5].flatMap(y => [[37.5, y], [70.5, y]]), LED4 = [[22.5, 139], [67.5, 139], [22.5, 179.5], [67.5, 179.5]];
function look(m) {
  const n = Math.max(m.ins.length, m.outs.length);
  if (m.type === "DI") return n > 8 ? ["di16", LED16, "sq"] : ["di8", LED8, "rect"];
  if (m.type === "DO" || m.type === "DIO") return n > 8 ? ["do16", LED16, "sq"] : ["do8", LED8, "rect"];
  if (m.type === "AI") return n > 4 ? ["ai8", LED8, "rect"] : ["ai4", LED4, "round"];
  if (m.type === "AO") return n > 4 ? ["ai8", LED8, "rect"] : ["ao", LED4, "round"];
  return ["serial", LED8, "rect"];
}
function headSvg() {      // the 750-8212 itself, drawn to the scale of the module pictures (908 high)
  const led = (id, x, y, t) => `<rect class="L" data-led="${id}" x="${x}" y="${y}" width="22" height="22" rx="2"/><text x="${x + 32}" y="${y + 18}">${t}</text>`;
  const jack = (y, t) => `<rect x="34" y="${y}" width="150" height="150" fill="#cfdde0" stroke="#7d8a8e"/><rect x="62" y="${y + 14}" width="98" height="122" fill="#7d8185"/><rect x="36" y="${y + 46}" width="50" height="56" fill="#a3a6a9" stroke="#6b6f72"/><text x="34" y="${y - 10}">${t}</text>`;
  const clamp = (x, y, c) => `<rect x="${x}" y="${y}" width="48" height="60" fill="${c}"/><circle cx="${x + 24}" cy="${y + 40}" r="14" fill="#44484c"/><rect x="${x + 12}" y="${y + 6}" width="24" height="12" fill="#e8e8e8"/>`;
  return `<svg class="headimg" viewBox="0 0 707 908" role="img" aria-label="Controller 750-8212" font-family="system-ui,sans-serif" font-size="21" font-weight="600"><g fill="#2f353d">
  <rect x="1" y="1" width="705" height="906" fill="#f4f5f6" stroke="#777"/><rect x="1" y="1" width="236" height="906" fill="#eceef0" stroke="#999"/><rect x="566" y="1" width="140" height="906" fill="#eef0f1" stroke="#999"/>
  <rect x="24" y="40" width="112" height="190" rx="3" fill="#d8dbde" stroke="#888"/><rect x="50" y="62" width="60" height="146" fill="#4c5156"/><text x="146" y="142">SD</text>
  <text x="24" y="282">S</text><rect x="46" y="256" width="34" height="92" fill="#b9bdc1" stroke="#777"/><rect x="51" y="288" width="24" height="28" fill="#4c5156"/><text x="90" y="278" font-size="17">RUN</text><text x="90" y="308" font-size="17">STOP</text><text x="90" y="340" font-size="17">RESET</text>
  ${jack(470, "X1")}${jack(690, "X2")}<rect class="L" data-led="x1" x="196" y="470" width="20" height="20" rx="2"/><rect class="L" data-led="x2" x="196" y="690" width="20" height="20" rx="2"/>
  ${["sys:SYS", "run:RUN", "io:I/O", "ms:MS", "ns:NS"].map((s, i) => led(s.split(":")[0], 268, 40 + i * 38, s.split(":")[1])).join("")}${[1, 2, 3, 4, 5, 6, 7].map(i => led("u" + i, 420, 40 + (i - 1) * 38, "U" + i)).join("")}
  <text x="268" y="372" font-size="30">PFC200</text><text x="268" y="404" font-size="24">750-8212</text>
  <rect x="318" y="456" width="150" height="330" rx="16" fill="#c3c7ca" stroke="#777"/><path d="M352 500h82l-12 242h-58z" fill="#3f4448"/>${[0, 1, 2, 3, 4].map(i => `<circle cx="378" cy="${540 + i * 40}" r="6" fill="#d8b04a"/>`).join("")}${[0, 1, 2, 3].map(i => `<circle cx="408" cy="${560 + i * 40}" r="6" fill="#d8b04a"/>`).join("")}<circle cx="393" cy="476" r="10" fill="#8b9094"/><circle cx="393" cy="768" r="10" fill="#8b9094"/><text x="296" y="826" font-size="19">X3  RS-232/485</text>
  <text x="588" y="40" font-size="18">24 V  0 V</text>${[0, 1].map(i => clamp(584, 330 + i * 78, "#c8553d") + clamp(638, 330 + i * 78, i ? "#5e87b8" : "#5e87b8")).join("")}<text x="588" y="318" font-size="18">+      -</text>${clamp(584, 540, "#c8553d")}${clamp(638, 540, "#5e87b8")}${clamp(584, 640, "#7fa35a")}${clamp(638, 640, "#7fa35a")}</g></svg>`;
}
function pIo(el, head) {
  const bar = h("div"), rack = h("div", { id: "rack" }), detail = h("div"), err = h("div"); let shape = "", sel = +sessionStorage.getItem("mod") || 1, io, alive = false;
  const manual = h("button", { onclick: go(async () => {
    if (io.mine) { await api("io/manual_end", {}); toast("Manual mode off, all outputs off"); }
    else if (await ask("Switch manual mode on?", "You can then switch real outputs from this page, whatever is connected to them. A Modbus client cannot write in the meantime. When you leave this page or the browser loses the connection, all outputs go off.", "Manual mode on", true)) await api("io/manual", { start: true });
    await load(); }) });
  head.append(h("span", { class: "grow" }), manual, h("button", { onclick: go(async () => { await api("io/rescan", {}); setTimeout(() => load().catch(() => { }), 1500); }, "Looking for modules. Outputs go off for a moment.") }, "Scan again"));
  const box = h("section", { class: "panel" }, bar, rack); el.append(err, box, detail);
  const led = (p, i, on, kind) => { const e = $(`[data-m="${p}-${i}"]`, rack); if (e) e.className = `led ${e.dataset.s}${on ? " " + kind : ""}`; };
  const write = q => go(async () => { await api("io/write", q); await load(); });
  function draw() {
    const running = io.running; manual.hidden = !running; manual.textContent = io.mine ? "End manual mode" : "Manual mode"; manual.className = io.mine ? "primary" : ""; manual.disabled = io.manual && !io.mine;
    box.classList.toggle("manual", !!io.mine);
    fill(bar, h("div", { class: "row mid" }, running ? badge("good", "Bus running") : badge("critical", "Bus stopped"), running && h("span", { class: "muted" }, `${io.modules.length} module${io.modules.length === 1 ? "" : "s"}, a cycle every ${io.config.cycle_ms} ms`),
      io.mine && badge("warning", "Manual mode: outputs follow this page"), io.manual && !io.mine && badge("warning", "Manual mode is used in another window"), io.simulated && badge("warning", "Simulated modules"), !io.manual && io.modbus && io.modbus.clients.length > 0 && badge("", `${io.modbus.clients.length} Modbus client${io.modbus.clients.length === 1 ? "" : "s"} connected`)));
    fill(err, !running && h("div", { class: "note critical" }, io.missing ? "The I/O bus needs three files from WAGO's firmware that may not be distributed with this system. See “I/O modules” in docs/INSTALL.md of the project." : "No connection to the modules: " + (io.offline || io.error) + ". Check that every module is seated and the end module is fitted. The controller keeps trying."));
    const key = JSON.stringify([running, io.modules.map(m => [m.id, m.ins.length, m.outs.length])]);
    if (key !== shape) {
      shape = key; const hd = h("div", { class: "mod", innerHTML: headSvg() });
      fill(rack, hd, io.modules.map(m => { const [img, pts, s] = look(m), n = Math.min(pts.length, Math.max(m.ins.length, m.outs.length)), w = { do8: 109, ai8: 109 }[img] || 108;
        return h("button", { class: "mod" + (s === "sq" ? " tall" : ""), "data-pos": m.pos, "aria-label": `Module ${m.pos}: ${m.part}`, title: `${m.pos}: ${m.part}`, onclick: () => { sel = m.pos; sessionStorage.setItem("mod", sel); draw(); } }, h("img", { src: `/static/modules/${img}.png`, alt: "" }), h("span", { class: "band " + m.type }, { SPECIAL: "SER", UNKNOWN: "?" }[m.type] || m.type),
          pts.slice(0, n).map(([x, y], i) => h("i", { class: "led " + s, "data-m": `${m.pos}-${i}`, "data-s": s, style: `left:${x / w * 100}%;top:${y / 9.08}%;width:${{ rect: 16, sq: 13, round: 30 }[s] / w * 100}%;height:${{ rect: 8, sq: 12, round: 30 }[s] / 9.08}%` })), h("span", { class: "pl" }, m.id & 0x8000 ? `${m.ins.length || m.outs.length}${m.type}` : m.part), h("span", { class: "pos" }, String(m.pos))); }),
        running && h("div", { class: "mod", title: "750-600 end module" }, h("img", { src: "/static/modules/600.png", alt: "End module" }))); fill(detail); detail.key = "";
    }
    for (const [k, v] of Object.entries(io.leds || {})) { const e = $(`[data-led="${k}"]`, rack); if (e) e.setAttribute("class", "L " + v); }
    (io.links || []).forEach((v, i) => { const e = $(`[data-led="x${i + 1}"]`, rack); if (e) e.setAttribute("class", "L " + (v ? "g" : "")); });
    for (const m of io.modules) { const d = m.id & 0x8000, c = m.outs.length ? m.outs : m.ins; c.forEach((x, i) => led(m.pos, i, d ? x.v : true, d ? "g" : x.diag ? "r" : "g")); $(`[data-pos="${m.pos}"]`, rack).classList.toggle("sel", m.pos === sel); }
    const m = io.modules.find(x => x.pos === sel) || io.modules[0]; if (!m) return fill(detail);
    const k = [m.pos, io.mine, shape].join();
    if (detail.key !== k) {        // build once, then only update the values, so that input fields keep what was typed
      detail.key = k; const d = m.id & 0x8000;
      const card = (c, i, out) => d ? h("div", { class: "ch" }, h("span", null, h("span", { class: "dot", "data-v": (out ? "o" : "i") + i }), out ? "DO " : "DI ", String(i + 1), h("div", { class: "muted mono" }, (out ? "coil " : "input ") + c.at)), out && toggle(c.v, `Output ${i + 1}`, async ev => write({ bit: c.at, value: ev.currentTarget.getAttribute("aria-checked") === "true" ? 0 : 1 })(), !io.mine))
        : h("div", { class: "ch word" }, h("span", null, (out ? "Output " : "Input ") + (i + 1), h("div", { class: "muted mono" }, "register " + (c.at + (out ? 0x200 : 0)))), h("span", { style: "text-align:right" }, h("b", { "data-v": (out ? "o" : "i") + i }), h("div", { class: "muted mono", "data-r": (out ? "o" : "i") + i })), out && io.mine && h("form", { class: "row mid", style: "margin:0", onsubmit: ev => { ev.preventDefault(); write({ word: c.at, value: Number($("input", ev.target).value) })(); } }, h("input", { type: "number", min: 0, max: 65535, value: c.v, "aria-label": `Raw value for output ${i + 1}` }), h("button", { class: "small" }, "Set")));
      const all = v => go(async () => { for (const c of m.outs) await api("io/write", { bit: c.at, value: v }); await load(); });
      fill(detail, panel(`Module ${m.pos}: ${m.part}`, h("p", { class: "muted" }, `${m.text}. Identification ${m.id & 0x8000 ? hex(m.id) : m.id}.` + (m.outs.length && !io.mine ? " Switch manual mode on to change outputs." : "")),
        m.ins.length > 0 && [h("h3", null, "Inputs"), h("div", { class: "chs" }, m.ins.map((c, i) => card(c, i, false)))], m.outs.length > 0 && [h("div", { class: "row mid", style: "margin:18px 0 8px" }, h("h3", { style: "margin:0" }, "Outputs"), d && io.mine && [h("button", { class: "small", onclick: all(1) }, "All on"), h("button", { class: "small", onclick: all(0) }, "All off")]), h("div", { class: "chs" }, m.outs.map((c, i) => card(c, i, true)))],
        !m.ins.length && !m.outs.length && h("p", null, "This module has no process data.")));
    }
    const up = (c, i, p) => { const v = $(`[data-v="${p + i}"]`, detail); if (!v) return; if (m.id & 0x8000) { v.classList.toggle("on", !!c.v); const s = v.closest(".ch").querySelector(".sw"); if (s) s.setAttribute("aria-checked", String(!!c.v)); } else { v.textContent = c.eng != null ? `${c.eng} ${c.unit}` : String(c.v); $(`[data-r="${p + i}"]`, detail).textContent = c.diag || `${c.v} = ${hex(c.v)}`; } };
    m.ins.forEach((c, i) => up(c, i, "i")); m.outs.forEach((c, i) => up(c, i, "o"));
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
    const port = h("input", { type: "number", min: 1, max: 65535, value: c.port, style: "width:110px" }), cyc = h("input", { type: "number", min: 5, max: 1000, value: c.cycle_ms, style: "width:110px" }), item = select([[8212, "750-8212 (this controller)"], [352, "750-352 coupler"], [362, "750-362 coupler"], ...([8212, 352, 362].includes(c.item) ? [] : [[c.item, String(c.item)]])], c.item);
    fill(top, h("section", { class: "panel" }, h("div", { class: "row mid" }, toggle(c.modbus, "Modbus TCP server", set({ modbus: !c.modbus })), h("b", null, c.modbus ? "Modbus TCP server is on" : "Modbus TCP server is off"), d.modbus.error && badge("critical", d.modbus.error)),
      h("p", null, "While on, the controller answers like a WAGO Ethernet coupler, and any device in the network can read the inputs and write the outputs. Modbus has no password."),
      h("form", { class: "row", onsubmit: ev => { ev.preventDefault(); set({ port: +port.value, cycle_ms: +cyc.value, item: +item.value })(); } }, field("TCP port", port), field("Bus cycle in ms", cyc), field("Reports itself as (0x2012, 0x2030)", item), h("button", { class: "primary" }, "Save"))));
  };
  every(2000, async () => {
    const first = !d, n = await api("io"); const changed = !d || JSON.stringify(d.config) !== JSON.stringify(n.config); d = n; if (first || changed) form(); if (!d.config) return;
    const w = d.modbus.watchdog; fill(state, h("dl", { class: "dl" }, [["Requests", String(d.modbus.requests)], ["Watchdog", ["not active", "running", "expired, outputs off"][w.state] + (w.time ? ` (${(w.time / 10).toFixed(1)} s)` : "")]].flatMap(([a, b]) => [h("dt", null, a), h("dd", null, b)])),
      d.modbus.clients.length ? tableEl(["Client", "Connected since", ">Requests"], d.modbus.clients.map(c => [c.peer.replace("::ffff:", ""), new Date(c.since * 1000).toLocaleTimeString(), c.requests])) : h("p", { class: "muted", style: "margin-top:12px" }, "No client is connected."));
    if (!d.image) return fill(map, h("p", { class: "muted" }, "The module bus is not running.")); const i = d.image, ai = i.in_first, ao = i.out_first, di = i.in_bits - ai, dq = i.out_bits - ao, rng = (a, n) => n ? `${hex(a)} to ${hex(a + n - 1)}` : "none";
    fill(map, tableEl(["Data", ">Size", "Registers", "Bits"], [["Analog inputs", `${ai / 16} words`, rng(0, ai / 16), ""], ["Digital inputs", `${di} bits`, rng(ai / 16, Math.ceil(di / 16)), rng(0, di)], ["Analog outputs", `${ao / 16} words`, rng(0, ao / 16), ""], ["Digital outputs", `${dq} bits`, rng(ao / 16, Math.ceil(dq / 16)), rng(0, dq)]]),
      h("p", { class: "muted", style: "margin-top:12px" }, "Reading 0x0000 gives inputs, writing 0x0000 sets outputs. Outputs can be read back 0x0200 higher."));
  });
  const R = [["0x0000 to 0x00FF", "Inputs (read), outputs (write)", "FC 3, 4, 6, 16, 22, 23"], ["0x0200 to 0x02FF", "Outputs, read back or write", "FC 3, 4, 6, 16, 22, 23"], ["0x6000 to 0x62FB", "Inputs / outputs from word 256 on", "same"], ["0x7000 to 0x72FB", "Outputs from word 256 on", "same"], ["Bits 0x0000, 0x0200", "Digital inputs / coils, coil read-back", "FC 1, 2, 5, 15"], ["Bits 0x8000, 0x9000", "From bit 512 on", "FC 1, 2, 5, 15"], ["0x1000 to 0x100B", "Watchdog: time, masks, trigger, status, stop, save", "FC 3, 6"], ["0x1020, 0x1021", "I/O LED error code and argument", "FC 3"], ["0x1022 to 0x1025", "Size in bits: analog out, analog in, digital out, digital in", "FC 3"], ["0x1028 to 0x102A", "Address source, statistics (9 words), number of connections", "FC 3"], ["0x1030, 0x1031", "Idle timeout in 0.1 s, MAC address (3 words)", "FC 3, 6"], ["0x2000 to 0x2008", "Constants for testing", "FC 3"], ["0x2010 to 0x2014", "Firmware, series 750, article number, version", "FC 3"], ["0x2020 to 0x2023", "Description texts", "FC 3"], ["0x2030 to 0x2033", "Module list; word 0 is the controller", "FC 3"], ["0x2040", "Restart the I/O with 0x55AA or 0xAA55", "FC 6"]];
  el.append(panel("Register map", h("p", { class: "muted" }, "Follows WAGO's 750-341 coupler manual. FC 11 returns the event counter."), tableEl(["Address", "Meaning", "Functions"], R.map(r => [h("span", { class: "mono" }, r[0]), r[1], r[2]]))));
}

// ---------------- Modbus client
const FC = [[1, "1 Read coils"], [2, "2 Read discrete inputs"], [3, "3 Read holding registers"], [4, "4 Read input registers"], [5, "5 Write single coil"], [6, "6 Write single register"], [11, "11 Get event counter"], [15, "15 Write multiple coils"], [16, "16 Write multiple registers"], [22, "22 Mask write register"], [23, "23 Read/write multiple registers"]];
const parseNum = (s, what) => { const t = String(s).trim(), v = /^-?(0x[0-9a-f]+|\d+)$/i.test(t) ? (t[0] === "-" ? -Number(t.slice(1)) : Number(t)) : NaN; if (Number.isNaN(v)) throw new Error(`${what}: “${t}” is not a number`); return v; };
async function pClient(el) {
  const m = page; let serial = false; try { serial = (await api("settings")).serial; } catch (e) { toast(e.message, true); } if (m !== page) return;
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
  el.append(h("form", { class: "panel", onsubmit: ev => { ev.preventDefault(); run.disabled = true; Promise.resolve().then(() => once(query())).catch(e => toast(e.message, true)).finally(() => run.disabled = false); } }, h("div", { class: "row" }, seg), tcp, rtu, h("div", { class: "row" }, field("Unit", inp("unit", { style: "width:80px" })), field("Timeout in ms", inp("timeout", { style: "width:110px" })), field("Function", i.fc)), args,
    h("div", { class: "row" }, run, pollB, field("every (ms)", inp("poll", { style: "width:100px" })), scanB)), h("section", { class: "panel" }, h("div", { class: "row mid" }, h("h2", { style: "margin:0" }, "Answer"), h("span", { class: "grow" }), field("Show registers as", i.format)), out), panel("Frames", frames));
  mode(v.transport); fcChange();
}

// ---------------- logs
const PRIO = ["emergency", "alert", "critical", "error", "warning", "notice", "info", "debug"];
function pLogs(el) {
  const body = h("tbody"), search = h("input", { placeholder: "Search", type: "search" }), pr = select([[7, "Everything"], [6, "Info and above"], [4, "Warnings and errors"], [3, "Errors only"]], 7), unit = select([["", "All services"]], ""), since = select([["", "Any time"], ["1h", "Last hour"], ["24h", "Last 24 hours"], ["7d", "Last 7 days"]], ""), n = select([100, 200, 500, 1000], 200), live = h("input", { type: "checkbox", checked: true }), set = h("div"); let cursor = "", m = page;
  const q = o => new URLSearchParams({ priority: pr.value, unit: unit.value, since: since.value, search: search.value, lines: n.value, ...o });
  const row = e => h("tr", null, h("td", null, new Date(e.t).toLocaleString()), h("td", null, badge(e.p < 4 ? "critical" : e.p === 4 ? "warning" : "", PRIO[e.p])), h("td", null, e.who), h("td", null, e.m));
  const load = async () => { const r = await api("logs?" + q()); if (m !== page) return; cursor = r.length ? r[r.length - 1].c : ""; fill(body, r.length ? r.reverse().map(row) : h("tr", null, h("td", { colspan: 4 }, "No entries match."))); };
  for (const e of [pr, unit, since, n]) e.onchange = go(load); let t; search.oninput = () => { clearTimeout(t); t = setTimeout(go(load), 400); };
  const conf = d => { const days = h("input", { type: "number", min: 0, max: 3650, value: d.days || "", placeholder: "no limit", style: "width:120px" }), mb = h("input", { type: "number", min: 16, max: 2000, value: d.megabytes || "", placeholder: "no limit", style: "width:120px" }); fill(set, h("p", null, `Logs use ${d.used} now.`), h("form", { class: "row", onsubmit: ev => { ev.preventDefault(); go(async () => conf(await api("logs/settings", { days: +days.value || 0, megabytes: +mb.value || 0 })), "Saved, older entries are deleted")(); } }, field("Delete entries older than (days)", days), field("Largest size (MB)", mb), h("button", { class: "primary" }, "Save"))); };
  el.append(panel("How much is kept", set), h("section", { class: "panel" }, h("div", { class: "row mid" }, search, pr, unit, since, n, h("label", { class: "c" }, live, "Live"), h("span", { class: "grow" }), h("a", { class: "button", href: "/api/logs/file" }, "Download all")), h("div", { class: "logbox" }, h("table", { class: "log" }, h("thead", null, h("tr", null, ["Time", "Level", "Source", "Message"].map(x => h("th", null, x)))), body))));
  go(async () => { const d = await api("logs/settings"); if (m !== page) return; conf(d); d.units.forEach(u => unit.append(h("option", { value: u }, u.replace(/\.service$/, "")))); })();
  let first = true; every(4000, async () => { if (first) { first = false; return load(); } if (!live.checked || !cursor) return; const r = await api("logs?" + q({ after: cursor })); if (r.length && m === page) { cursor = r[r.length - 1].c; body.prepend(...r.reverse().map(row)); while (body.childElementCount > 2000) body.lastChild.remove(); } });
}

// ---------------- storage
function pStorage(el) {
  const disks = h("div"), use = h("div", null, h("p", { class: "muted" }, "Adding up folders. This takes a few seconds.")), copy = h("div"); let d, built = "", proof = "", m = page;
  el.append(disks, panel("What uses the space", use), panel("Copy to the internal flash", copy));
  const show = () => {
    fill(disks, h("div", { class: "cols" }, d.disks.map(k => h("section", { class: "panel" }, h("div", { class: "row mid" }, h("h2", { style: "margin:0" }, `${k.title}, ${size(k.size)}`), k.parts.some(p => p.root) && badge("good", "Started from here")), k.parts.filter(p => p.root).map(p => { const pc = p.used / (p.used + p.free) * 100; return h("div", { style: "margin-bottom:14px" }, h("div", { class: "bar", role: "img", "aria-label": pc.toFixed(0) + " percent used" }, h("i", { style: `width:${pc}%` })), h("div", { class: "muted" }, `${size(p.used)} used, ${size(p.free)} free`)); }),
      tableEl(["Partition", ">Size", "Contents"], k.parts.map(p => [p.name, size(p.size), p.purpose || p.label || p.fs || ""])), k.wear && h("p", { class: "muted", style: "margin-top:10px" }, `Wear: ${k.wear > 10 ? "past its rated life" : `up to ${k.wear * 10} % of its rated life used`}${k.spare ? `, spare blocks ${k.spare}` : ""}.`)))));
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
  const old = h("input", { type: "password", autocomplete: "current-password" }), n1 = h("input", { type: "password", autocomplete: "new-password" }), n2 = h("input", { type: "password", autocomplete: "new-password" }); cols.append(panel("Password for these pages", h("div", { class: "row" }, field("Current", old), field("New (10 characters or more)", n1), field("New again", n2), save(async () => { if (n1.value !== n2.value) throw new Error("The two new passwords differ"); await api("password", { old: old.value, new: n1.value }); old.value = n1.value = n2.value = ""; }, "Password changed, other browsers are logged out"))));
  const enc = toggle(d.https, "Encrypted pages", go(async () => { await api("settings/https", { on: !d.https }); route(); })); cols.append(panel("Encryption", h("div", { class: "row mid" }, enc, h("span", null, "Offer the pages on port 443 as well (HTTPS)"), d.https && !S.secure && h("a", { href: "https://" + location.hostname }, "Open")), h("p", { class: "muted" }, "The controller signs its own certificate, so the browser shows a warning the first time.")));
  const power = (a, t, x) => h("button", { class: "danger", onclick: go(async () => { if (await ask(t + "?", x, t, true)) { await api("power", { action: a }); toast(a === "reboot" ? "Restarting. This takes about a minute." : "Shutting down"); } }) }, t); cols.append(panel("Power", h("p", null, "All outputs go off."), h("div", { class: "row" }, power("reboot", "Restart", "The controller and its outputs are off for about a minute."), power("poweroff", "Shut down", "Afterwards the controller starts only when its supply is switched off and on."))));
}
start();
