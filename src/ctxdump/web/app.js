// ctxdump browser interface. State lives on the server; this file draws it and sends choices back.
import { get, post, signIn, waitJob, cancelJob, setAuthLostHandler, ApiError } from "./api.js";
import { h, fmtTokens, parseTokens, toast, openMenu, openPopover, closePopover, openModal } from "./util.js";

const LEVELS = [[0, "Full"], [1, "Light"], [2, "Signatures"], [3, "API only"], [4, "Tree only"]];
const LEVEL_NAME = { 0: "full", 1: "light", 2: "signatures", 3: "api only", 4: "tree only" };
const BADGE_CLASS = {
  full: "lv-0", light: "lv-1", signatures: "lv-2", "api only": "lv-3",
  "tree only": "lv-4", omitted: "lv-omit", hidden: "lv-hidden",
};
const ROW_H = 26;   // fixed row height, so only the rows in view need to exist
const ROW_BUFFER = 8;
const MARKER = /(\{ \/\* \.\.\. \d+ lines? \*\/ \}|\.\.\.  # \d+ lines?)/;

const $ = (id) => document.getElementById(id);
const S = {
  state: null, caps: {}, tree: null,
  expanded: new Set([""]), selected: null, flat: [],
  preview: null, previewPath: null, previewSeq: 0, analysisId: 0, fitApplied: false, busy: false,
};

const baseName = (p) => p.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;
const parentOf = (p) => (p.includes("/") ? p.slice(0, p.lastIndexOf("/")) : "");
const narrow = () => window.matchMedia("(max-width: 899px)").matches;
const capitalize = (s) => s.charAt(0).toUpperCase() + s.slice(1);

// --- small pieces of UI state -----------------------------------------------------------------

function showOverlay(title, text) {
  $("overlay-title").textContent = title;
  $("overlay-text").textContent = text;
  $("overlay").hidden = false;
}

function fail(e) {
  if (e instanceof ApiError && e.status === 0) return showOverlay("Connection lost", e.message);
  if (e instanceof ApiError && e.status === 401) return; // the sign-in handler already explained
  toast(e.message || String(e), "error");
}

const setStatus = (text) => { $("status").textContent = text; };

function setBusy(on) {
  S.busy = on;
  for (const id of ["copy-btn", "save-btn", "fit-btn", "unfit-btn", "reset-btn"]) $(id).disabled = on;
}

function setPane(name) {
  $("app").dataset.pane = name;
  for (const t of document.querySelectorAll(".tab")) t.classList.toggle("active", t.dataset.pane === name);
}

function showApp(on) {
  $("app").hidden = !on;
  $("welcome").hidden = on;
}

// --- top bar and welcome ------------------------------------------------------------------------

function renderTop() {
  const st = S.state;
  $("folder-path").textContent = st.open ? st.root : "Open a folder…";
  const recent = (st.recent || []).filter((p) => p !== st.root).slice(0, 3);
  $("recent").replaceChildren(...recent.map((p) =>
    h("button", { class: "chip", type: "button", title: p, onclick: () => openProject(p) }, baseName(p))));
  $("welcome-recent").replaceChildren(...(st.recent || []).slice(0, 5).map((p) =>
    h("button", { class: "chip", type: "button", title: p, onclick: () => openProject(p) }, p)));
}

// --- loading --------------------------------------------------------------------------------------

async function refresh({ analyze = true } = {}) {
  try {
    S.tree = await get("/api/tree");
  } catch (e) {
    return fail(e);
  }
  renderTree();
  renderMeter();
  renderCounts();
  if (S.previewPath) loadPreview(S.previewPath, { quiet: true });
  if (analyze && !S.tree.totals.exact) scheduleAnalyze();
}

let analyzeTimer = null;
function scheduleAnalyze() {
  clearTimeout(analyzeTimer);
  analyzeTimer = setTimeout(runAnalyze, 200);
}

async function runAnalyze() {
  const id = ++S.analysisId;
  setStatus("Measuring…");
  let job;
  try {
    ({ job } = await post("/api/analyze"));
  } catch (e) {
    return fail(e);
  }
  let res;
  try {
    res = await waitJob(job, (j) => { if (id === S.analysisId) setStatus(`Measuring ${j.done} / ${j.total}`); });
  } catch (e) {
    return fail(e);
  }
  if (id !== S.analysisId) return; // a newer measurement replaced this one
  setStatus("");
  if (res.status === "done") await refresh({ analyze: false });
  else if (res.status === "error") toast(res.error, "error");
}

async function loadProject() {
  S.selected = null;
  S.preview = null;
  S.previewPath = null;
  S.expanded = new Set([""]);
  showApp(true);
  setPane("files");
  try {
    S.tree = await get("/api/tree");
  } catch (e) {
    return fail(e);
  }
  for (const c of S.tree.root.children) if (c.type === "dir") S.expanded.add(c.path);
  renderTree();
  renderMeter();
  renderCounts();
  renderPreview();
  if (!S.tree.totals.exact) scheduleAnalyze();
}

async function openProject(path) {
  setStatus("Opening…");
  try {
    const { job } = await post("/api/open", { path });
    const res = await waitJob(job);
    if (res.status === "error") throw new ApiError(res.error);
    if (res.status !== "done") return;
    S.state = res.result;
    S.fitApplied = false;
    $("unfit-btn").hidden = true;
    renderTop();
    await loadProject();
  } catch (e) {
    fail(e);
  } finally {
    setStatus("");
  }
}

// --- the tree -------------------------------------------------------------------------------------

function flatten() {
  const out = [{ n: S.tree.root, depth: 0 }];
  const walk = (node, depth) => {
    for (const c of node.children) {
      out.push({ n: c, depth });
      if (c.type === "dir" && S.expanded.has(c.path)) walk(c, depth + 1);
    }
  };
  if (S.expanded.has("")) walk(S.tree.root, 1);
  S.flat = out;
}

function tokenText(n) {
  if (n.type === "file" && (n.hidden || !n.checked)) return "—";
  if (n.type === "dir" && n.tokens === 0) return "—";
  return (n.exact ? "" : "~") + fmtTokens(n.tokens);
}

function badgeFor(n) {
  if (n.type === "file") return { label: n.badge, cls: BADGE_CLASS[n.badge] || "" };
  if (n.level === "mixed") return { label: "mixed", cls: "lv-mixed" };
  if (n.level == null) return { label: "⋯", cls: "" };
  return { label: LEVEL_NAME[n.level], cls: `lv-${n.level}` };
}

function rowFor(n, depth, index) {
  const isDir = n.type === "dir";
  const open = isDir && S.expanded.has(n.path);
  const cb = h("input", {
    type: "checkbox", class: "cb", disabled: n.hidden, "aria-label": `Include ${n.name}`,
    onclick: (e) => e.stopPropagation(),
    onchange: () => setChecked(n.path, cb.checked),
  });
  cb.checked = n.checked === true;
  cb.indeterminate = n.checked === "partial";

  const { label, cls } = badgeFor(n);
  const badge = h("button", {
    class: `badge ${cls}${n.pinned ? " pinned" : ""}`, type: "button", "aria-haspopup": "menu",
    title: n.pinned ? "Set by you or by fit-to-budget" : "Change detail level",
    onclick: (e) => { e.stopPropagation(); showLevelMenu(badge, n); },
  }, `${label} ▾`);

  const row = h("div", {
    class: "row" + (n.path === S.selected ? " selected" : "") + (n.hidden ? " hidden-file" : "") + (!n.hidden && n.checked === false ? " off" : ""),
    role: "treeitem", "aria-level": String(depth + 1), "aria-selected": String(n.path === S.selected),
    "aria-posinset": String(index + 1), "aria-setsize": String(S.flat.length),
    "aria-expanded": isDir ? String(open) : false, "data-path": n.path,
    onclick: () => selectRow(n),
  },
    h("button", {
      class: "twisty" + (isDir ? "" : " none"), type: "button", tabindex: "-1", "aria-label": open ? "Collapse" : "Expand",
      onclick: (e) => { e.stopPropagation(); toggleExpand(n.path); },
    }, isDir ? (open ? "▾" : "▸") : ""),
    cb,
    h("span", { class: `name ${isDir ? "folder" : "file"}`, title: n.path || n.name }, n.name),
    badge,
    h("span", { class: "tok" }, tokenText(n)));
  row.style.paddingLeft = 8 + depth * 16 + "px";
  return row;
}

function renderTree() {
  const tree = $("tree");
  flatten();
  if (S.tree.totals.files === 0) {
    tree.replaceChildren(h("div", { class: "empty row" }, "No files found in this folder."));
    return;
  }
  if (!$("tree-spacer")) {
    tree.replaceChildren(h("div", { id: "tree-spacer", class: "tree-spacer" }, h("div", { id: "tree-window", class: "tree-window" })));
  }
  $("tree-spacer").style.height = S.flat.length * ROW_H + "px";
  renderWindow();
}

// Only the rows near the viewport are in the page; the spacer keeps the scroll bar honest.
function renderWindow() {
  const win = $("tree-window");
  if (!win) return;
  const tree = $("tree");
  const first = Math.max(0, Math.floor(tree.scrollTop / ROW_H) - ROW_BUFFER);
  const last = Math.min(S.flat.length, Math.ceil((tree.scrollTop + tree.clientHeight) / ROW_H) + ROW_BUFFER);
  win.style.top = first * ROW_H + "px";
  win.replaceChildren(...S.flat.slice(first, last).map(({ n, depth }, i) => rowFor(n, depth, first + i)));
}

function ensureVisible(i) {
  const tree = $("tree");
  const top = i * ROW_H;
  if (top < tree.scrollTop) tree.scrollTop = top;
  else if (top + ROW_H > tree.scrollTop + tree.clientHeight) tree.scrollTop = top + ROW_H - tree.clientHeight;
}

function highlight() {
  const i = S.flat.findIndex((r) => r.n.path === S.selected);
  if (i >= 0) ensureVisible(i);
  renderWindow();
}

function toggleExpand(path) {
  if (S.expanded.has(path)) S.expanded.delete(path);
  else S.expanded.add(path);
  renderTree();
}

function selectRow(n) {
  S.selected = n.path;
  if (n.type === "dir") {
    toggleExpand(n.path);
    return;
  }
  highlight();
  loadPreview(n.path);
  if (narrow()) setPane("preview");
}

function showLevelMenu(anchor, n) {
  const items = [];
  if (n.type === "dir" || n.kind === "code") {
    items.push({ label: "Default", onSelect: () => setLevel(n.path, null) });
    for (const [lv, name] of LEVELS) {
      items.push({ label: name, checked: n.level === lv, onSelect: () => setLevel(n.path, lv) });
    }
    items.push({ separator: true });
  }
  items.push(n.hidden
    ? { label: "Show in bundle", onSelect: () => setHidden(n.path, false) }
    : { label: "Hide from bundle", onSelect: () => setHidden(n.path, true) });
  openMenu(anchor, items);
}

function onTreeKey(e) {
  if (!S.flat.length || e.target.closest("input, button")) return;
  const i = S.flat.findIndex((r) => r.n.path === S.selected);
  const cur = i >= 0 ? S.flat[i].n : null;
  const go = (j) => {
    const k = Math.max(0, Math.min(S.flat.length - 1, j));
    const n = S.flat[k].n;
    S.selected = n.path;
    highlight();
    if (n.type === "file") loadPreview(n.path);
  };
  switch (e.key) {
    case "ArrowDown": go(i + 1); break;
    case "ArrowUp": go(i < 0 ? 0 : i - 1); break;
    case "ArrowRight":
      if (cur && cur.type === "dir" && !S.expanded.has(cur.path)) toggleExpand(cur.path);
      else go(i + 1);
      break;
    case "ArrowLeft":
      if (cur && cur.type === "dir" && S.expanded.has(cur.path)) toggleExpand(cur.path);
      else if (cur) go(S.flat.findIndex((r) => r.n.path === parentOf(cur.path)));
      break;
    case " ":
      if (cur && !cur.hidden) setChecked(cur.path, cur.checked !== true);
      break;
    case "Enter":
      if (cur && cur.type === "dir") toggleExpand(cur.path);
      else if (cur && narrow()) setPane("preview");
      break;
    default: return;
  }
  e.preventDefault();
}

// --- choices -----------------------------------------------------------------------------------------

async function act(fn) {
  try {
    await fn();
  } catch (e) {
    return fail(e);
  }
  await refresh();
}
const setChecked = (path, checked) => act(() => post("/api/set_checked", { path, checked }));
const setLevel = (path, level) => act(() => post("/api/set_level", { path, level }));
const setHidden = (path, hidden) => act(() => post("/api/set_hidden", { path, hidden }));

// --- preview --------------------------------------------------------------------------------------------

async function loadPreview(path, { quiet = false } = {}) {
  S.previewPath = path;
  const seq = ++S.previewSeq;
  try {
    const p = await get("/api/preview", { path });
    if (seq !== S.previewSeq) return;
    const sameFile = S.preview && S.preview.path === p.path;
    S.preview = p;
    renderPreview({ keepScroll: sameFile });
  } catch (e) {
    if (!quiet) fail(e);
  }
}

function renderPreview({ keepScroll = false } = {}) {
  const p = S.preview;
  const head = $("preview-header");
  const body = $("preview-body");
  if (!p) {
    head.replaceChildren();
    body.replaceChildren(h("div", { class: "empty" }, "Select a file to see what it adds to the bundle."));
    return;
  }
  head.replaceChildren(...[
    h("span", { class: "file-path", title: p.path }, p.path),
    h("span", { class: `badge ${BADGE_CLASS[p.badge] || ""}` }, p.badge),
    h("span", { class: "grow" }),
    h("span", {}, p.text == null ? "" : `~${fmtTokens(p.tokens)} tokens`),
    p.included ? null : h("button", {
      class: "btn btn-secondary small", type: "button", onclick: () => setChecked(p.path, true),
    }, "Include"),
  ].filter(Boolean)); // replaceChildren would print a literal "null"

  const frag = document.createDocumentFragment();
  if (!p.included) frag.append(h("div", { class: "notice" }, "Not in the bundle. This is what it would add."));
  if (p.text == null) {
    frag.append(h("div", { class: "empty" }, p.note ? capitalize(p.note) + "." : "Nothing to show for this file."));
  } else {
    const lines = p.text.split("\n");
    if (lines[lines.length - 1] === "") lines.pop();
    for (const line of lines) {
      const m = MARKER.exec(line);
      frag.append(m
        ? h("span", { class: "line omitted" }, line.slice(0, m.index), h("span", { class: "marker" }, m[0]), line.slice(m.index + m[0].length))
        : h("span", { class: "line" }, line));
    }
    if (p.truncated) frag.append(h("div", { class: "empty" }, "… preview truncated"));
  }
  const top = body.scrollTop;
  body.replaceChildren(frag);
  body.scrollTop = keepScroll ? top : 0;
}

// --- meter and budget --------------------------------------------------------------------------------------

function renderCounts() {
  const t = S.tree.totals;
  $("counts").textContent = `${t.included} of ${t.files} files` + (t.hidden ? ` · ${t.hidden} hidden` : "");
}

function renderMeter() {
  const t = S.tree.totals;
  const budget = S.state.settings.budget;
  $("meter-num").textContent = (t.exact ? "" : "~") + fmtTokens(t.tokens) + (budget ? ` / ${fmtTokens(budget)}` : " tokens");
  const ratio = budget ? t.tokens / budget : 0;
  const fill = $("meter-fill");
  fill.style.width = Math.min(100, ratio * 100) + "%";
  fill.className = "bar-fill" + (ratio > 1 ? " over" : ratio > 0.8 ? " warn" : "");
  let isPreset = false;
  for (const b of document.querySelectorAll(".preset")) {
    const on = Number(b.dataset.budget) === budget;
    isPreset = isPreset || on;
    b.classList.toggle("active", on);
  }
  const input = $("budget-input");
  if (document.activeElement !== input) input.value = budget && !isPreset ? fmtTokens(budget) : "";
  $("fit-btn").disabled = S.busy || !budget;
}

async function setBudget(n) {
  try {
    await post("/api/settings", { budget: n });
    S.state.settings.budget = n;
  } catch (e) {
    return fail(e);
  }
  await refresh({ analyze: false });
}

async function fit() {
  const budget = S.state.settings.budget;
  if (!budget) return;
  setBusy(true);
  setStatus("Fitting…");
  try {
    const { job } = await post("/api/fit", { target: budget });
    const res = await waitJob(job, (j) => setStatus(`Fitting… ${j.done} / ${j.total}`));
    if (res.status === "error") throw new ApiError(res.error);
    if (res.status === "done") {
      const r = res.result;
      S.fitApplied = r.lowered > 0;
      $("unfit-btn").hidden = !S.fitApplied;
      toast(r.met
        ? (r.lowered ? `Fitted: lowered detail on ${r.lowered} file${r.lowered === 1 ? "" : "s"}.` : "Already within budget.")
        : `Could not reach ${fmtTokens(r.target)}; the smallest bundle is about ${fmtTokens(r.final_tokens)}.`,
      r.met ? "ok" : "warn");
    }
  } catch (e) {
    fail(e);
  } finally {
    setBusy(false);
    setStatus("");
  }
  await refresh();
}

async function clearFit() {
  S.fitApplied = false;
  $("unfit-btn").hidden = true;
  await act(() => post("/api/clear_fit"));
}

async function resetAll() {
  S.fitApplied = false;
  $("unfit-btn").hidden = true;
  await act(() => post("/api/reset"));
}

// --- copy and save ---------------------------------------------------------------------------------------------

async function buildBundle() {
  setStatus("Building…");
  try {
    const { job } = await post("/api/bundle", {});
    const res = await waitJob(job, (j) => setStatus(`Building… ${j.done} / ${j.total}`));
    if (res.status !== "done") throw new ApiError(res.error || "The bundle was not built.");
    return res.result;
  } finally {
    setStatus("");
  }
}

async function copyFallback(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* try the older way */ }
  const ta = h("textarea", { class: "offscreen", "aria-hidden": "true" });
  ta.value = text;
  document.body.append(ta);
  ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch { ok = false; }
  ta.remove();
  return ok;
}

function showManualCopy(text) {
  const box = h("textarea", { class: "copybox", readonly: true, "aria-label": "Bundle text" });
  box.value = text;
  openModal({
    title: "Copy the bundle", wide: true,
    content: [h("p", {}, "Your browser would not let ctxdump use the clipboard. Press Ctrl+C (or Cmd+C) to copy:"), box],
  });
  box.focus();
  box.select();
}

async function copyBundle() {
  setBusy(true);
  try {
    // Start writing to the clipboard right away, handing over a promise for the text. Browsers
    // require the write to begin inside the click, even though building takes a moment.
    const built = buildBundle();
    let copied = false;
    try {
      if (navigator.clipboard && window.ClipboardItem) {
        const blob = built.then((r) => new Blob([r.text], { type: "text/plain" }));
        await navigator.clipboard.write([new ClipboardItem({ "text/plain": blob })]);
        copied = true;
      }
    } catch { /* fall through */ }
    const r = await built;
    if (!copied) copied = await copyFallback(r.text);
    if (copied) {
      const budget = S.state.settings.budget;
      const over = budget && r.tokens > budget ? ` (over your ${fmtTokens(budget)} budget)` : "";
      toast(`Copied about ${fmtTokens(r.tokens)} tokens from ${r.files} files${over}.`, "ok");
    } else {
      showManualCopy(r.text);
    }
  } catch (e) {
    fail(e);
  } finally {
    setBusy(false);
  }
}

async function saveBundle() {
  setBusy(true);
  try {
    const r = await buildBundle();
    const url = URL.createObjectURL(new Blob([r.text], { type: "text/markdown" }));
    const a = h("a", { href: url, download: `${S.state.name}.ctxdump.md` });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    toast(`Saved about ${fmtTokens(r.tokens)} tokens from ${r.files} files.`, "ok");
  } catch (e) {
    fail(e);
  } finally {
    setBusy(false);
  }
}

// --- settings -------------------------------------------------------------------------------------------------------

async function saveSettings(changes) {
  try {
    S.state.settings = await post("/api/settings", changes);
  } catch (e) {
    return fail(e);
  }
  await refresh();
}

function openSettings() {
  const s = S.state.settings;
  const level = h("select", {
    "aria-label": "Default detail level",
    onchange: () => saveSettings({ default_level: Number(level.value) }),
  }, LEVELS.slice(0, 4).map(([v, name]) => h("option", { value: String(v), selected: v === s.default_level }, name)));
  const lines = h("input", {
    type: "number", min: "0", max: "200", value: String(s.max_body_lines), "aria-label": "Lines kept by Light",
    onchange: () => saveSettings({ max_body_lines: Math.max(0, Math.floor(Number(lines.value) || 0)) }),
  });
  const docs = h("input", { type: "checkbox", onchange: () => saveSettings({ include_docs: docs.checked }) });
  docs.checked = s.include_docs;
  const other = h("input", { type: "checkbox", onchange: () => saveSettings({ include_other: other.checked }) });
  other.checked = s.include_other;

  const content = [
    h("div", { class: "field" }, h("span", {}, "Default detail"), level),
    h("div", { class: "field" }, h("span", {}, "Light keeps bodies up to (lines)"), lines),
    h("label", { class: "field" }, h("span", {}, "Include docs in full"), docs),
    h("label", { class: "field" }, h("span", {}, "Include other file types"), other),
    h("div", { class: "menu-sep" }),
    h("div", { class: "field" },
      h("button", { class: "btn btn-secondary small", type: "button", onclick: newWindow }, "New window"),
      h("button", { class: "btn btn-secondary small", type: "button", onclick: quit }, "Quit ctxdump")),
  ];
  openPopover($("settings-btn"), content, "settings");
}

async function newWindow() {
  closePopover();
  try {
    const { code } = await post("/api/new_link");
    window.open(`${location.origin}/#code=${code}`, "_blank", "noopener");
  } catch (e) {
    fail(e);
  }
}

async function quit() {
  closePopover();
  try { await post("/api/quit"); } catch { /* it is stopping */ }
  showOverlay("ctxdump has stopped", "You can close this tab. Run ctxdump again to come back.");
}

// --- choosing a folder ------------------------------------------------------------------------------------------------------

function openFolderModal() {
  let curPath = null;
  let modal = null;
  const open = (p) => { modal.close(); openProject(p); };

  const input = h("input", {
    type: "text", placeholder: "Paste a folder path", value: S.state.root || "", "aria-label": "Folder path",
    onkeydown: (e) => {
      if (e.key !== "Enter" || !input.value.trim()) return;
      e.preventDefault(); // otherwise the Enter keypress lands on whatever gets focus when the dialog closes
      open(input.value.trim());
    },
  });
  const nativeBtn = S.caps.native_picker
    ? h("button", { class: "btn btn-secondary", type: "button", onclick: () => pickNative(modal, curPath) }, "Choose folder…")
    : null;
  const openBtn = h("button", { class: "btn btn-primary", type: "button", onclick: () => input.value.trim() && open(input.value.trim()) }, "Open");
  const crumb = h("span", { class: "cur" });
  const up = h("button", { class: "btn btn-secondary small", type: "button", disabled: true }, "Up");
  const list = h("div", { class: "dirlist" });
  const roots = h("div", { class: "roots" });
  const useBtn = h("button", { class: "btn btn-primary", type: "button", onclick: () => curPath && open(curPath) }, "Use this folder");

  async function load(path) {
    let d;
    try {
      d = await get("/api/list_dir", path ? { path } : {});
    } catch (e) {
      toast(e.message, "error");
      return;
    }
    curPath = d.path;
    crumb.textContent = d.path;
    up.disabled = !d.parent;
    up.onclick = () => d.parent && load(d.parent);
    const sep = d.path.includes("\\") ? "\\" : "/";
    list.replaceChildren(...(d.dirs.length
      ? d.dirs.map((name) => h("button", { type: "button", onclick: () => load(d.path.endsWith(sep) ? d.path + name : d.path + sep + name) }, name))
      : [h("div", { class: "none" }, "No sub-folders here.")]));
  }

  const recents = (S.state.recent || []).map((p) =>
    h("button", { class: "chip", type: "button", title: p, onclick: () => open(p) }, baseName(p)));

  modal = openModal({
    title: "Open a project folder", wide: true,
    content: [
      h("div", { class: "open-row" }, input, nativeBtn, openBtn),
      recents.length ? h("div", { class: "section-title" }, "Recent") : null,
      recents.length ? h("div", { class: "recents" }, recents) : null,
      h("div", { class: "section-title" }, "Browse"),
      roots,
      h("div", { class: "crumbs" }, up, crumb),
      list,
    ],
    actions: [useBtn],
  });
  get("/api/roots").then((rs) => roots.replaceChildren(...rs.map((r) =>
    h("button", { class: "chip", type: "button", onclick: () => load(r.path) }, r.name)))).catch(() => {});
  load(S.state.root ? parentOf2(S.state.root) : null);
}

// Parent folder of an absolute path in either style, for starting the browser next to the current project.
function parentOf2(p) {
  const i = Math.max(p.lastIndexOf("/"), p.lastIndexOf("\\"));
  return i > 0 ? p.slice(0, i) : p;
}

async function pickNative(modal, initial) {
  setStatus("Waiting for the folder dialog…");
  try {
    const { job } = await post("/api/pick_folder", initial ? { initial } : {});
    const res = await waitJob(job);
    if (res.status === "error") throw new ApiError(res.error);
    if (res.status === "done" && res.result.path) {
      modal.close();
      await openProject(res.result.path);
    }
  } catch (e) {
    fail(e);
  } finally {
    setStatus("");
  }
}

// --- start-up -------------------------------------------------------------------------------------------------------------

function wire() {
  $("folder-btn").onclick = openFolderModal;
  $("welcome-open").onclick = openFolderModal;
  $("settings-btn").onclick = openSettings;
  $("copy-btn").onclick = copyBundle;
  $("save-btn").onclick = saveBundle;
  $("reset-btn").onclick = resetAll;
  $("fit-btn").onclick = fit;
  $("unfit-btn").onclick = clearFit;
  for (const t of document.querySelectorAll(".tab")) t.onclick = () => setPane(t.dataset.pane);
  for (const b of document.querySelectorAll(".preset")) {
    b.onclick = () => {
      const n = Number(b.dataset.budget);
      setBudget(S.state.settings.budget === n ? null : n);
    };
  }
  $("budget-input").onchange = (e) => {
    const text = e.target.value.trim();
    if (!text) return setBudget(null);
    const n = parseTokens(text);
    if (n) setBudget(n);
    else toast("Enter a number of tokens, like 40k or 32000.", "warn");
  };
  $("tree").addEventListener("keydown", onTreeKey);
  let frame = 0;
  const redraw = () => { if (!frame) frame = requestAnimationFrame(() => { frame = 0; renderWindow(); }); };
  $("tree").addEventListener("scroll", redraw);
  window.addEventListener("resize", redraw);
}

async function boot() {
  setAuthLostHandler(() => showOverlay("Signed out", "This session has ended. Start ctxdump again and open the new link."));
  try {
    await signIn();
  } catch (e) {
    showOverlay("Not signed in", e.message);
    return;
  }
  try {
    [S.state, S.caps] = await Promise.all([get("/api/state"), get("/api/capabilities")]);
  } catch (e) {
    fail(e);
    return;
  }
  wire();
  renderTop();
  if (S.state.open) {
    await loadProject();
  } else {
    showApp(false);
  }
}

boot();