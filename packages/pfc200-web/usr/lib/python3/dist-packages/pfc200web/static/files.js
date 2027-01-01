"use strict";
// ---------------- files in the home directory: list, upload, download (part of the page Storage)
const UPLOADS = [];             // go on while another page is shown
let uploading = false, filesShown = null;
const bytes = n => n < 1000 ? n + " B" : size(n);
window.addEventListener("beforeunload", ev => { if (uploading) ev.preventDefault(); });

/** One file with progress. fetch cannot report the progress of an upload */
function sendFile(u) {
  return new Promise((ok, no) => {
    const x = u.x = new XMLHttpRequest(); x.open("PUT", `/api/files?path=${encodeURIComponent(u.path)}${u.replace ? "&replace=1" : ""}`);
    x.upload.onprogress = ev => { u.done = ev.loaded; if (filesShown) filesShown.progress(); };
    x.onload = () => { let d = {}; try { d = JSON.parse(x.responseText); } catch { } x.status === 200 ? ok() : no(new Error(x.status === 401 ? "please log in again" : d.error || x.statusText || "refused")); };
    x.onerror = () => no(new Error("the connection was lost")); x.onabort = () => no(new Error("cancelled")); x.send(u.file);
  });
}
async function runUploads() {
  if (uploading) return; uploading = true; let u;
  while ((u = UPLOADS.find(x => x.state === "waiting"))) {
    u.state = "running"; if (filesShown) filesShown.progress();
    try { await sendFile(u); u.state = "done"; } catch (e) { u.state = "failed"; u.error = e.message; }
    u.file = u.x = null; if (filesShown) { filesShown.progress(); filesShown.load(u.folder); }
  }
  uploading = false;
}

function filesPanel() {
  const m = page, crumbs = h("nav", { class: "crumbs", "aria-label": "Folder" }), list = h("div"), ups = h("div", { class: "ups" }), note = h("p", { class: "muted" }), pick = h("input", { type: "file", multiple: true, hidden: true });
  const hidden = h("input", { type: "checkbox", checked: !!store("hidden"), onchange: () => { store("hidden", hidden.checked); draw(); } }), choose = h("button", { class: "primary", onclick: () => pick.click() }, "Choose files");
  const el = h("section", { class: "panel files" }, h("div", { class: "row mid" }, h("h2", { style: "margin:0" }, "Files in the home directory"), h("span", { class: "grow" }), h("label", { class: "c muted" }, hidden, "Show hidden files"), choose, pick), h("p", { class: "muted" }, "Drop files anywhere on this page to upload them to the folder shown here. Click a file to download it."), crumbs, ups, list, note);
  let path = "", d = null; const join = n => path ? path + "/" + n : n;
  const open = p => go(async () => { const x = await api("files?path=" + encodeURIComponent(p)); if (m !== page) return; path = p; d = x; draw(); });
  function draw() {
    const parts = path ? path.split("/") : []; fill(crumbs, [["Home", ""], ...parts.map((x, i) => [x, parts.slice(0, i + 1).join("/")])].map(([t, p], i, a) => [i > 0 && " › ", i === a.length - 1 ? h("b", null, t) : h("button", { class: "small", onclick: open(p) }, t)]));
    choose.disabled = !d.writable; const l = d.entries.filter(x => hidden.checked || x.name[0] !== ".").sort((a, b) => (b.kind === "dir") - (a.kind === "dir") || a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }));
    fill(list, !l.length ? h("p", { class: "muted" }, d.entries.length ? "Only hidden files here." : "This folder is empty.") : table(["Name", ">Size", ">Changed"], l.map(x => [
      x.kind === "dir" ? h("button", { class: "fname dir", onclick: open(join(x.name)) }, x.name + "/") : x.kind === "file" ? h("a", { class: "fname", href: "/api/files/get?path=" + encodeURIComponent(join(x.name)), download: x.name, title: "Download" }, x.name) : h("span", { class: "fname muted", title: "Cannot be downloaded here" }, x.name),
      x.kind === "file" ? bytes(x.size) : "", new Date(x.time * 1000).toLocaleString()])));
    note.textContent = `${bytes(d.free)} free for uploads.` + (d.writable ? "" : " You may not write to this folder.") + (d.more ? ` Only the first ${d.entries.length} entries are shown.` : "");
  }
  function progress() {
    fill(ups, UPLOADS.map(u => h("div", { class: "up" }, h("span", { class: "fname" }, u.path), u.state === "running" ? [fillBar(u.done, u.size || 1), h("span", { class: "num muted" }, u.done < u.size ? `${(u.done / u.size * 100).toFixed(0)} %` : "saving")] : u.state === "waiting" ? h("span", { class: "muted" }, "waiting") : badge(u.state === "done" ? "good" : "critical", u.state === "done" ? "Uploaded" : u.error),
      h("button", { class: "small", onclick: () => { if (u.state === "running") return u.x && u.x.abort(); UPLOADS.splice(UPLOADS.indexOf(u), 1); progress(); } }, u.state === "running" || u.state === "waiting" ? "Cancel" : "Hide"))));
  }
  const add = async files => {
    if (!d) return; const folder = path, x = await api("files?path=" + encodeURIComponent(folder)), there = new Map(x.entries.map(e => [e.name, e])); if (m !== page) return; if (!x.writable) throw new Error("You may not write to this folder");
    let room = x.free - UPLOADS.reduce((n, u) => n + (["waiting", "running"].includes(u.state) ? u.size : 0), 0);
    for (const f of files) {
      const old = there.get(f.name), p = folder ? folder + "/" + f.name : f.name;
      if (old && old.kind === "dir") { toast(`There is a folder called ${f.name}`, true); continue; }
      if (f.size > room) { toast(`${f.name}: not enough space`, true); continue; }
      if (UPLOADS.some(u => u.path === p && ["waiting", "running"].includes(u.state))) { toast(`${f.name} is already being uploaded`, true); continue; }
      if (old && !await ask(`Replace ${f.name}?`, `This file is already there (${bytes(old.size)}). The old content will be lost.`, "Replace", true)) continue;
      const before = UPLOADS.findIndex(u => u.path === p); if (before >= 0) UPLOADS.splice(before, 1);
      room -= f.size; UPLOADS.push({ path: p, folder, file: f, size: f.size, done: 0, replace: !!old, state: "waiting" });
    }
    (filesShown || { progress() { } }).progress(); runUploads();
  };
  pick.onchange = async () => { const f = [...pick.files]; pick.value = ""; await go(() => add(f))(); };
  // the whole page takes files; without this the browser would open a file that misses the panel
  const has = ev => ev.dataTransfer && [...ev.dataTransfer.types].includes("Files"); let timer;
  const over = ev => { if (!has(ev)) return; ev.preventDefault(); ev.dataTransfer.dropEffect = "copy"; el.classList.add("drop"); clearTimeout(timer); timer = setTimeout(() => el.classList.remove("drop"), 300); };
  const drop = ev => {
    if (!has(ev)) return; ev.preventDefault(); el.classList.remove("drop"); if (document.querySelector("dialog[open]")) return;
    const items = [...ev.dataTransfer.items].filter(i => i.kind === "file").map(i => [i.webkitGetAsEntry && i.webkitGetAsEntry(), i.getAsFile()]), files = items.filter(([e]) => !e || e.isFile).map(x => x[1]).filter(Boolean);
    if (items.some(([e]) => e && e.isDirectory)) toast("Folders cannot be uploaded. Pack them into a zip or tar file first.", true); if (files.length) go(() => add(files))();
  };
  window.addEventListener("dragover", over); window.addEventListener("drop", drop);
  const me = filesShown = { progress, load: f => { if (f === path) open(path)(); } }; leave.push(() => { window.removeEventListener("dragover", over); window.removeEventListener("drop", drop); if (filesShown === me) filesShown = null; });
  progress(); open("")(); return el;
}
