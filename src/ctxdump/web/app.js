// ctxdump browser interface. State lives on the server; this file draws it and sends choices back.
import { get, post, signIn, waitJob, sleep, setAuthLostHandler, ApiError } from "./api.js";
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
  prefs: { theme: "system", save_dir: "" },
  view: "file", output: null, outputPart: 0, outputSeq: 0, outputStale: true, outputLoading: false,
};
const MAX_STYLED_LINES = 4000;
const MAX_OUTPUT_CHARS = 1500000;
const HEAD_LINE = /^#{1,3} /;
const CAPTION_LINE = /^\*[^*].*\*$/;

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
  for (const id of ["copy-btn", "save-btn", "fit-btn", "unfit-btn", "split-btn", "reset-btn"]) $(id).disabled = on;
}

function setPane(name) {
  $("app").dataset.pane = name;
  for (const t of document.querySelectorAll(".tab")) t.classList.toggle("active", t.dataset.pane === name);
}

function showApp(on) {
  $("app").hidden = !on;
  $("welcome").hidden = on;
}

// --- theme -------------------------------------------------------------------------------------------

const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
const isDark = () => document.documentElement.getAttribute("data-theme") === "dark";

function applyTheme(pref) {
  const dark = pref === "dark" || (pref !== "light" && systemDark.matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  try { window.localStorage.setItem("ctxdump-theme", pref); } catch { /* storage may be blocked */ }
  const btn = $("theme-btn");
  btn.setAttribute("aria-pressed", String(dark));
  btn.title = dark ? "Switch to the light theme" : "Switch to the dark theme";
}
systemDark.addEventListener("change", () => { if (S.prefs.theme === "system") applyTheme("system"); });

async function setTheme(pref) {
  S.prefs.theme = pref;
  applyTheme(pref);
  try {
    await post("/api/prefs", { theme: pref });
  } catch (e) {
    fail(e);
  }
}

const toggleTheme = () => setTheme(isDark() ? "light" : "dark");

// --- top bar and welcome ------------------------------------------------------------------------

function renderTop() {
  const st = S.state;
  document.title = st.open ? `${st.name} · ctxdump` : "ctxdump"; // tells tabs apart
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
  S.outputStale = true;
  if (S.view === "output") scheduleOutput();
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
  S.output = null;
  S.outputStale = true;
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
  showFile(n.path);
  if (narrow()) setPane("preview");
}

function showFile(path) {
  S.view = "file";
  loadPreview(path);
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
    if (n.type === "file") showFile(n.path);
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

function viewSwitch() {
  const btn = (v, label) => h("button", {
    class: "seg-btn" + (S.view === v ? " on" : ""), type: "button", "aria-pressed": String(S.view === v),
    onclick: () => setView(v),
  }, label);
  return h("div", { class: "seg", role: "group", "aria-label": "Preview mode" }, btn("file", "File"), btn("output", "Output"));
}

function setView(v) {
  S.view = v;
  if (v === "output" && (!S.output || S.outputStale)) loadOutput();
  renderPreview();
}

let outputTimer = null;
function scheduleOutput() {
  clearTimeout(outputTimer);
  outputTimer = setTimeout(loadOutput, 300);
}

async function loadOutput() {
  const seq = ++S.outputSeq;
  S.outputLoading = true;
  renderPreview({ keepScroll: true });
  try {
    const r = await buildBundle({ view: true, quiet: true });
    if (seq !== S.outputSeq) return;
    S.output = r;
    S.outputStale = false;
    if (S.outputPart >= r.parts.length) S.outputPart = 0;
  } catch (e) {
    if (seq === S.outputSeq && e.status !== 499) fail(e);
  } finally {
    if (seq === S.outputSeq) {
      S.outputLoading = false;
      renderPreview({ keepScroll: true });
    }
  }
}

// Text goes in as plain text nodes. Past a few thousand lines it is one block, which is far cheaper to draw.
function fillText(body, text, { structure = false, keepScroll = false, before = [] } = {}) {
  const frag = document.createDocumentFragment();
  frag.append(...before);
  let shown = text;
  let cut = false;
  if (shown.length > MAX_OUTPUT_CHARS) {
    shown = shown.slice(0, MAX_OUTPUT_CHARS);
    cut = true;
  }
  const lines = shown.split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  if (lines.length > MAX_STYLED_LINES) {
    frag.append(h("span", { class: "line" }, lines.join("\n")));
  } else {
    let fence = 0; // length of the code fence we are inside, or 0
    for (const line of lines) {
      const m = MARKER.exec(line);
      let cls = "line";
      if (structure) {
        const f = /^(`{3,})/.exec(line);
        if (fence) {
          if (f && f[1].length >= fence && line.trim() === f[1]) { fence = 0; cls += " tag"; }
        } else if (f) {
          fence = f[1].length;
          cls += " tag";
        } else if (HEAD_LINE.test(line)) {
          cls += " head";
        } else if (CAPTION_LINE.test(line)) {
          cls += " tag";
        }
      }
      frag.append(m
        ? h("span", { class: cls + " omitted" }, line.slice(0, m.index), h("span", { class: "marker" }, m[0]), line.slice(m.index + m[0].length))
        : h("span", { class: cls }, line));
    }
  }
  if (cut) frag.append(h("div", { class: "empty" }, "… showing the first part only. Copy or save to get everything."));
  const top = body.scrollTop;
  body.replaceChildren(frag);
  body.scrollTop = keepScroll ? top : 0;
}

function renderOutput(head, body, keepScroll) {
  const r = S.output;
  const parts = r ? r.parts : [];
  const part = parts[Math.min(S.outputPart, Math.max(parts.length - 1, 0))];
  const select = parts.length > 1
    ? h("select", {
        class: "part-select", "aria-label": "Part",
        onchange: () => { S.outputPart = Number(select.value); renderPreview(); },
      }, parts.map((p, i) => h("option", { value: String(i), selected: i === S.outputPart }, `Part ${p.index} of ${p.count} · ~${fmtTokens(p.tokens)}`)))
    : null;
  head.replaceChildren(...[
    viewSwitch(),
    h("span", { class: "file-path" }, "final output"),
    select,
    h("span", { class: "grow" }),
    r ? h("span", {}, parts.length > 1 ? `~${fmtTokens(r.tokens)} tokens in ${parts.length} parts` : `~${fmtTokens(r.tokens)} tokens`) : null,
  ].filter(Boolean));
  if (!part) {
    body.replaceChildren(h("div", { class: "empty" }, S.outputLoading ? "Building the output…" : "Nothing to show yet."));
    return;
  }
  const note = S.outputStale || S.outputLoading ? [h("div", { class: "notice" }, "Updating…")] : [];
  fillText(body, part.text, { structure: true, keepScroll, before: note });
}

function renderPreview({ keepScroll = false } = {}) {
  const head = $("preview-header");
  const body = $("preview-body");
  if (S.view === "output") {
    renderOutput(head, body, keepScroll);
    return;
  }
  const p = S.preview;
  if (!p) {
    head.replaceChildren(viewSwitch());
    body.replaceChildren(h("div", { class: "empty" }, "Select a file to see what it adds to the bundle."));
    return;
  }
  head.replaceChildren(...[
    viewSwitch(),
    h("span", { class: "file-path", title: p.path }, p.path),
    h("span", { class: `badge ${BADGE_CLASS[p.badge] || ""}` }, p.badge),
    h("span", { class: "grow" }),
    h("span", {}, p.text == null ? "" : `~${fmtTokens(p.tokens)} tokens`),
    p.included ? null : h("button", {
      class: "btn btn-secondary small", type: "button", onclick: () => setChecked(p.path, true),
    }, "Include"),
  ].filter(Boolean)); // replaceChildren would print a literal "null"

  if (p.text == null) {
    const msg = p.note ? capitalize(p.note) + "." : "Nothing to show for this file.";
    body.replaceChildren(...(p.included ? [] : [h("div", { class: "notice" }, "Not in the bundle.")]), h("div", { class: "empty" }, msg));
    return;
  }
  fillText(body, p.text, {
    keepScroll,
    before: p.included ? [] : [h("div", { class: "notice" }, "Not in the bundle. This is what it would add.")],
  });
  if (p.truncated) body.append(h("div", { class: "empty" }, "… preview truncated"));
}

// --- meter and budget --------------------------------------------------------------------------------------

function renderCounts() {
  const t = S.tree.totals;
  $("counts").textContent = `${t.included} of ${t.files} files` + (t.hidden ? ` · ${t.hidden} hidden` : "");
}

function renderMeter() {
  const t = S.tree.totals;
  const st = S.state.settings;
  const budget = st.budget;
  const splitting = !!(st.split && budget);
  const parts = t.parts || 1;
  let label = (t.exact ? "" : "~") + fmtTokens(t.tokens);
  if (splitting) label += ` · ${parts} part${parts === 1 ? "" : "s"} of up to ${fmtTokens(budget)}`;
  else label += budget ? ` / ${fmtTokens(budget)}` : " tokens";
  $("meter-num").textContent = label;
  const ratio = splitting ? t.tokens / (budget * parts) : budget ? t.tokens / budget : 0;
  const fill = $("meter-fill");
  fill.style.width = Math.min(100, ratio * 100) + "%";
  fill.className = "bar-fill" + (!splitting && ratio > 1 ? " over" : !splitting && ratio > 0.8 ? " warn" : "");
  let isPreset = false;
  for (const b of document.querySelectorAll(".preset")) {
    const on = Number(b.dataset.budget) === budget;
    isPreset = isPreset || on;
    b.classList.toggle("active", on);
  }
  const input = $("budget-input");
  if (document.activeElement !== input) input.value = budget && !isPreset ? fmtTokens(budget) : "";
  $("fit-btn").disabled = S.busy || !budget;
  const sb = $("split-btn");
  sb.classList.toggle("on", splitting);
  sb.setAttribute("aria-pressed", String(splitting));
  sb.disabled = S.busy;
}

async function setBudget(n) {
  try {
    // Without a budget there is no part size, so splitting switches off with it.
    S.state.settings = await post("/api/settings", n === null && S.state.settings.split ? { budget: null, split: false } : { budget: n });
  } catch (e) {
    return fail(e);
  }
  await refresh({ analyze: false });
}

async function toggleSplit() {
  const st = S.state.settings;
  if (!st.split && !st.budget) {
    toast("Pick a budget first. It becomes the size of each part.", "warn");
    return;
  }
  await saveSettings({ split: !st.split });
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

const isSplitting = () => !!(S.state.settings.split && S.state.settings.budget);

async function buildBundle({ view = false, quiet = false } = {}) {
  if (!quiet) setStatus("Building…");
  try {
    const { job } = await post("/api/bundle", { view });
    const res = await waitJob(job, (j) => { if (!quiet) setStatus(`Building… ${j.done} / ${j.total}`); });
    if (res.status === "cancelled") throw new ApiError("cancelled", 499);
    if (res.status !== "done") throw new ApiError(res.error || "The bundle was not built.");
    return res.result;
  } finally {
    if (!quiet) setStatus("");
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
    if (!isSplitting()) {
      try {
        if (navigator.clipboard && window.ClipboardItem) {
          const blob = built.then((r) => new Blob([r.parts[0].text], { type: "text/plain" }));
          await navigator.clipboard.write([new ClipboardItem({ "text/plain": blob })]);
          copied = true;
        }
      } catch { /* fall through */ }
    }
    const r = await built;
    if (r.parts.length > 1) {
      showParts(r);
      return;
    }
    const text = r.parts[0].text;
    if (!copied) copied = await copyFallback(text);
    if (copied) {
      const budget = S.state.settings.budget;
      const over = budget && r.tokens > budget ? ` (over your ${fmtTokens(budget)} budget)` : "";
      toast(`Copied about ${fmtTokens(r.tokens)} tokens from ${r.files} files${over}.`, "ok");
    } else {
      showManualCopy(text);
    }
  } catch (e) {
    fail(e);
  } finally {
    setBusy(false);
  }
}

// One clipboard holds one text, so a split bundle is copied part by part.
function showParts(r) {
  let modal = null;
  const rows = r.parts.map((p) => {
    const btn = h("button", {
      class: "btn btn-secondary small", type: "button",
      onclick: async () => {
        const ok = await copyFallback(p.text);
        btn.textContent = ok ? "Copied ✓" : "Copy failed";
        if (!ok) showManualCopy(p.text);
      },
    }, "Copy");
    return h("div", { class: "part-row" },
      h("span", { class: "part-name" }, `Part ${p.index} of ${p.count}`),
      h("span", { class: "part-meta" }, `~${fmtTokens(p.tokens)} tokens · ${p.files} file${p.files === 1 ? "" : "s"}`),
      btn);
  });
  modal = openModal({
    title: `Split into ${r.parts.length} parts`, wide: true,
    content: [
      h("p", {}, "Paste the parts into your chat one after another, in order. Each part says which one it is."),
      h("div", { class: "parts" }, rows),
    ],
    actions: [h("button", { class: "btn btn-secondary", type: "button", onclick: () => { modal.close(); openSaveCard(r); } }, "Save as files…")],
  });
}

function partName(name, index, count) {
  if (count === 1) return name;
  const dot = name.lastIndexOf(".");
  const stem = dot > 0 ? name.slice(0, dot) : name;
  const ext = dot > 0 ? name.slice(dot) : "";
  return `${stem}.part-${index}-of-${count}${ext}`;
}

async function downloadParts(r, name) {
  for (const p of r.parts) {
    const url = URL.createObjectURL(new Blob([p.text], { type: "text/markdown" }));
    const a = h("a", { href: url, download: partName(name, p.index, p.count) });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    if (r.parts.length > 1) await sleep(300); // gives the browser time to start each download
  }
  toast(r.parts.length === 1 ? `Downloaded ${name}.` : `Downloaded ${r.parts.length} files.`, "ok");
}

async function saveBundle() {
  setBusy(true);
  let r;
  try {
    r = await buildBundle();
  } catch (e) {
    fail(e);
    return;
  } finally {
    setBusy(false);
  }
  openSaveCard(r);
}

function confirmReplace(message) {
  return new Promise((resolve) => {
    let decided = false;
    const answer = (v) => { decided = true; resolve(v); modal.close(); };
    const modal = openModal({
      title: "Replace existing files?",
      content: [h("p", {}, `These already exist: ${message.replace(/^already exists: /, "")}.`), h("p", { class: "hint" }, "Replacing overwrites them.")],
      actions: [
        h("button", { class: "btn btn-secondary", type: "button", onclick: () => answer(false) }, "Cancel"),
        h("button", { class: "btn btn-primary", type: "button", onclick: () => answer(true) }, "Replace"),
      ],
      onClose: () => { if (!decided) resolve(false); },
    });
  });
}

async function saveToFolder(modal, dir, name, overwrite = false) {
  setStatus("Saving…");
  try {
    const { job } = await post("/api/save", { dir, name, overwrite });
    const res = await waitJob(job);
    if (res.status === "error") {
      if (res.error_code === "exists" && !overwrite) {
        setStatus("");
        if (await confirmReplace(res.error)) await saveToFolder(modal, dir, name, true);
        return;
      }
      throw new ApiError(res.error);
    }
    if (res.status !== "done") return;
    modal.close();
    S.prefs.save_dir = res.result.dir;
    const files = res.result.files;
    toast(files.length === 1 ? `Saved ${files[0].path}` : `Saved ${files.length} files to ${res.result.dir}`, "ok", 8000);
  } catch (e) {
    fail(e);
  } finally {
    setStatus("");
  }
}

function openSaveCard(r) {
  const server = !!S.caps.server_save;
  const base = `${S.state.name}.ctxdump.md`;
  const dir = h("input", { type: "text", value: S.prefs.save_dir || "", "aria-label": "Folder" });
  const name = h("input", { type: "text", value: base, "aria-label": "File name", class: "wide" });
  const list = h("div", { class: "save-list" });
  const fileName = () => name.value.trim() || base;
  const draw = () => list.replaceChildren(...r.parts.map((p) => h("div", { class: "save-file" },
    h("span", {}, partName(fileName(), p.index, p.count)), h("span", {}, `~${fmtTokens(p.tokens)} tokens`))));
  name.addEventListener("input", draw);
  draw();

  const browse = h("button", {
    class: "btn btn-secondary small", type: "button",
    onclick: async () => { const p = await chooseFolder(dir.value.trim() || null); if (p) dir.value = p; },
  }, "Browse…");
  const rows = [];
  if (server) rows.push(h("label", {}, "Folder"), dir, browse);
  rows.push(h("label", {}, "File name"), name);

  let modal = null;
  const download = h("button", {
    class: server ? "btn btn-secondary" : "btn btn-primary", type: "button",
    onclick: () => { modal.close(); downloadParts(r, fileName()); },
  }, "Download");
  const save = server ? h("button", {
    class: "btn btn-primary", type: "button",
    onclick: () => {
      const d = dir.value.trim();
      if (!d) { toast("Choose a folder first.", "warn"); return; }
      saveToFolder(modal, d, fileName());
    },
  }, "Save to folder") : null;
  const enter = (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault(); // keeps the Enter keypress from reaching whatever regains focus afterwards
    (save || download).click();
  };
  name.addEventListener("keydown", enter);
  dir.addEventListener("keydown", enter);

  const notes = [];
  if (r.parts.length > 1) notes.push(`The bundle is split into ${r.parts.length} files, one per part.`);
  notes.push(server
    ? "Download hands the file to your browser, which picks the place and may ask before saving several files."
    : "Your browser decides where downloads go, and may ask before saving several files.");
  modal = openModal({
    title: r.parts.length > 1 ? `Save ${r.parts.length} files` : "Save bundle", wide: true,
    content: [h("div", { class: "save-grid" }, rows), list, h("p", { class: "hint" }, notes.join(" "))],
    actions: [download, save].filter(Boolean),
  });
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
  const follow = h("input", {
    type: "checkbox",
    onchange: () => setTheme(follow.checked ? "system" : (isDark() ? "dark" : "light")),
  });
  follow.checked = S.prefs.theme === "system";
  const quitList = h("div", { class: "quit-list", hidden: true }, [
    ["Close this tab", closeThisTab],
    ["Close other tabs", closeOtherTabs],
    ["Close all tabs (stops ctxdump)", closeAllTabs],
  ].map(([label, action]) => h("button", {
    class: "menu-item", type: "button", role: "menuitem",
    onclick: () => { closePopover(); action(); },
  }, label)));
  const quitBtn = h("button", {
    class: "btn btn-secondary small", type: "button", "aria-haspopup": "menu", "aria-expanded": "false",
    title: "Close this tab, the other tabs, or everything",
    onclick: () => {
      quitList.hidden = !quitList.hidden;
      quitBtn.setAttribute("aria-expanded", String(!quitList.hidden));
      quitBtn.textContent = quitList.hidden ? "Quit ▾" : "Quit ▴";
    },
  }, "Quit ▾");
  const logHint = h("div", { class: "hint" });
  const showLogHint = () => {
    logHint.textContent = S.prefs.log ? `Writing to ${S.prefs.log_path}` : "Off. Nothing is written to disk.";
  };
  const log = h("input", {
    type: "checkbox",
    onchange: async () => {
      try {
        S.prefs = await post("/api/prefs", { log: log.checked });
      } catch (e) {
        log.checked = !log.checked;
        fail(e);
      }
      showLogHint();
    },
  });
  log.checked = !!S.prefs.log;
  showLogHint();
  const content = [
    h("div", { class: "field" }, h("span", {}, "Default detail"), level),
    h("div", { class: "field" }, h("span", {}, "Light keeps bodies up to (lines)"), lines),
    h("label", { class: "field" }, h("span", {}, "Include docs in full"), docs),
    h("label", { class: "field" }, h("span", {}, "Include other file types"), other),
    h("label", { class: "field" }, h("span", {}, "Match my system theme"), follow),
    h("label", { class: "field" }, h("span", { title: "Records errors and what ctxdump is doing, for troubleshooting" }, "Write a log file"), log),
    logHint,
    h("div", { class: "menu-sep" }),
    h("div", { class: "field" },
      h("button", { class: "btn btn-secondary small", type: "button", title: "Open this project in a new tab that you can change independently", onclick: () => newWindow(true) }, "Duplicate tab"),
      h("button", { class: "btn btn-secondary small", type: "button", title: "Open a new tab with no project, to work on something else", onclick: () => newWindow(false) }, "New blank tab")),
    h("div", { class: "field" }, h("span", { class: "hint" }, "Each tab has its own project and choices."), quitBtn),
    quitList,
  ];
  openPopover($("settings-btn"), content, "settings");
}

async function newWindow(duplicate) {
  closePopover();
  try {
    const { code } = await post("/api/new_link", { duplicate });
    window.open(`${location.origin}/#code=${code}`, "_blank", "noopener");
  } catch (e) {
    fail(e);
  }
}

let closing = false;
let heartbeat = null;

async function closeThisTab() {
  let stopping = false;
  try {
    ({ stopping } = await post("/api/close_tab"));
  } catch { /* the session may already be gone */ }
  closing = true;
  clearInterval(heartbeat);
  window.close(); // only works for tabs that ctxdump opened itself; otherwise the message below stays
  showOverlay("This tab is closed", stopping
    ? "That was the last tab, so ctxdump has stopped. You can close this tab."
    : "You can close this tab.");
}

async function closeOtherTabs() {
  try {
    const { closed } = await post("/api/close_others");
    toast(closed ? `Closed ${closed} other tab${closed === 1 ? "" : "s"}.` : "There are no other tabs.", closed ? "ok" : "info");
  } catch (e) {
    fail(e);
  }
}

async function closeAllTabs() {
  try { await post("/api/quit"); } catch { /* it is stopping */ }
  closing = true;
  clearInterval(heartbeat);
  showOverlay("ctxdump has stopped", "Every tab has stopped. You can close them. Run ctxdump again to come back.");
}

// Tabs check in now and then, even in the background (browsers slow them to about once a minute). The app
// stays up while any tab is open, stops soon after the last one closes, and a tab that was closed from
// elsewhere finds out without needing a click.
function startHeartbeat() {
  const ping = () => { if (!closing) get("/api/state").catch(fail); };
  heartbeat = setInterval(ping, 20000);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") ping(); });
}

// --- choosing a folder ------------------------------------------------------------------------------------------------------

// The in-page folder browser: used when there is no native dialog, and for browsing in general.
function folderBrowser() {
  let cur = null;
  const crumb = h("span", { class: "cur" });
  const up = h("button", { class: "btn btn-secondary small", type: "button", disabled: true }, "Up");
  const list = h("div", { class: "dirlist" });
  const roots = h("div", { class: "roots" });

  async function load(path) {
    let d;
    try {
      d = await get("/api/list_dir", path ? { path } : {});
    } catch (e) {
      toast(e.message, "error");
      return;
    }
    cur = d.path;
    crumb.textContent = d.path;
    up.disabled = !d.parent;
    up.onclick = () => d.parent && load(d.parent);
    const sep = d.path.includes("\\") ? "\\" : "/";
    list.replaceChildren(...(d.dirs.length
      ? d.dirs.map((name) => h("button", { type: "button", onclick: () => load(d.path.endsWith(sep) ? d.path + name : d.path + sep + name) }, name))
      : [h("div", { class: "none" }, "No sub-folders here.")]));
  }

  get("/api/roots").then((rs) => roots.replaceChildren(...rs.map((r) =>
    h("button", { class: "chip", type: "button", onclick: () => load(r.path) }, r.name)))).catch(() => {});
  return { el: h("div", {}, roots, h("div", { class: "crumbs" }, up, crumb), list), load, current: () => cur };
}

async function pickNativePath(initial) {
  setStatus("Waiting for the folder dialog…");
  try {
    const { job } = await post("/api/pick_folder", initial ? { initial } : {});
    const res = await waitJob(job);
    if (res.status === "error") throw new ApiError(res.error);
    return res.status === "done" ? res.result.path : null;
  } catch (e) {
    fail(e);
    return null;
  } finally {
    setStatus("");
  }
}

// Resolves to a folder path, or null if the person backed out.
function chooseFolder(initial) {
  if (S.caps.native_picker) return pickNativePath(initial);
  return new Promise((resolve) => {
    let done = false;
    const br = folderBrowser();
    const use = h("button", {
      class: "btn btn-primary", type: "button",
      onclick: () => { done = true; modal.close(); resolve(br.current()); },
    }, "Use this folder");
    const modal = openModal({
      title: "Choose a folder", wide: true, content: br.el, actions: [use],
      onClose: () => { if (!done) resolve(null); },
    });
    br.load(initial);
  });
}

function openFolderModal() {
  let modal = null;
  const open = (p) => { modal.close(); openProject(p); };
  const br = folderBrowser();

  const input = h("input", {
    type: "text", placeholder: "Paste a folder path", value: S.state.root || "", "aria-label": "Folder path",
    onkeydown: (e) => {
      if (e.key !== "Enter" || !input.value.trim()) return;
      e.preventDefault(); // otherwise the Enter keypress lands on whatever gets focus when the dialog closes
      open(input.value.trim());
    },
  });
  const nativeBtn = S.caps.native_picker
    ? h("button", {
        class: "btn btn-secondary", type: "button",
        onclick: async () => { const p = await pickNativePath(br.current()); if (p) open(p); },
      }, "Choose folder…")
    : null;
  const openBtn = h("button", { class: "btn btn-primary", type: "button", onclick: () => input.value.trim() && open(input.value.trim()) }, "Open");
  const useBtn = h("button", { class: "btn btn-primary", type: "button", onclick: () => br.current() && open(br.current()) }, "Use this folder");
  const recents = (S.state.recent || []).map((p) =>
    h("button", { class: "chip", type: "button", title: p, onclick: () => open(p) }, baseName(p)));

  modal = openModal({
    title: "Open a project folder", wide: true,
    content: [
      h("div", { class: "open-row" }, input, nativeBtn, openBtn),
      recents.length ? h("div", { class: "section-title" }, "Recent") : null,
      recents.length ? h("div", { class: "recents" }, recents) : null,
      h("div", { class: "section-title" }, "Browse"),
      br.el,
    ],
    actions: [useBtn],
  });
  br.load(S.state.root ? parentOf2(S.state.root) : null);
}

// Parent folder of an absolute path in either style, for starting the browser next to the current project.
function parentOf2(p) {
  const i = Math.max(p.lastIndexOf("/"), p.lastIndexOf("\\"));
  return i > 0 ? p.slice(0, i) : p;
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
  $("split-btn").onclick = toggleSplit;
  $("theme-btn").onclick = toggleTheme;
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
  setAuthLostHandler(() => {
    if (closing) return;
    clearInterval(heartbeat);
    window.close();
    showOverlay("This tab was closed", "Its session has ended. To keep working, use Duplicate tab or New blank tab in Settings from another ctxdump tab, or start ctxdump again.");
  });
  try {
    await signIn();
  } catch (e) {
    showOverlay("Not signed in", e.message);
    return;
  }
  try {
    [S.state, S.caps, S.prefs] = await Promise.all([get("/api/state"), get("/api/capabilities"), get("/api/prefs")]);
  } catch (e) {
    fail(e);
    return;
  }
  wire();
  applyTheme(S.prefs.theme);
  startHeartbeat();
  renderTop();
  if (S.state.open) {
    await loadProject();
  } else {
    showApp(false);
  }
}

boot();