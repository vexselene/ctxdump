// Small DOM helpers. Text is only ever inserted as text nodes, never as HTML.
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid);
  return el;
}

export function fmtTokens(n) {
  if (n < 1000) return String(n);
  if (n < 100000) return (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
  return Math.round(n / 1000) + "k";
}

// "40k", "1.5m", "32000" -> a number of tokens, or null if it is not one.
export function parseTokens(text) {
  const m = /^\s*(\d+(?:\.\d+)?)\s*([kKmM]?)\s*$/.exec(text);
  if (!m) return null;
  const n = Math.round(parseFloat(m[1]) * { "": 1, k: 1e3, m: 1e6 }[m[2].toLowerCase()]);
  return n > 0 ? n : null;
}

export function toast(message, kind = "info", ms = 4500) {
  const box = document.getElementById("toasts");
  const el = h("div", { class: `toast ${kind}`, role: "status" }, message);
  box.append(el);
  setTimeout(() => el.remove(), ms);
}

// --- popovers and menus -------------------------------------------------------------------------
let current = null;

function onOutside(e) {
  if (current && !current.contains(e.target)) closePopover();
}
function onEscape(e) {
  if (e.key === "Escape") closePopover();
}

export function closePopover() {
  if (!current) return;
  current.remove();
  current = null;
  document.removeEventListener("pointerdown", onOutside, true);
  document.removeEventListener("keydown", onEscape, true);
}

export function openPopover(anchor, content, cls = "") {
  closePopover();
  const pop = h("div", { class: `popover ${cls}`.trim() }, content);
  document.body.append(pop);
  const r = anchor.getBoundingClientRect();
  const left = Math.max(8, Math.min(r.left, window.innerWidth - pop.offsetWidth - 8));
  let top = r.bottom + 4;
  if (top + pop.offsetHeight > window.innerHeight - 8) top = Math.max(8, r.top - pop.offsetHeight - 4);
  pop.style.left = left + "px";      // CSSOM assignments are allowed by the page's CSP
  pop.style.top = top + "px";
  current = pop;
  setTimeout(() => {
    document.addEventListener("pointerdown", onOutside, true);
    document.addEventListener("keydown", onEscape, true);
  });
  return pop;
}

export function openMenu(anchor, items) {
  const body = items.map((it) =>
    it.separator
      ? h("div", { class: "menu-sep" })
      : h("button", {
          class: "menu-item" + (it.checked ? " on" : ""),
          role: "menuitem",
          onclick: () => { closePopover(); it.onSelect(); },
        }, h("span", { class: "tick" }, it.checked ? "✓" : ""), it.label));
  const pop = openPopover(anchor, body, "menu");
  const first = pop.querySelector(".menu-item.on") || pop.querySelector(".menu-item");
  if (first) first.focus();
}

// --- modal ----------------------------------------------------------------------------------------
export function openModal({ title, content, actions = [], wide = false, onClose = null }) {
  const previous = document.activeElement;
  const close = () => {
    backdrop.remove();
    document.removeEventListener("keydown", onKey, true);
    if (previous && previous.isConnected && previous.offsetParent !== null) previous.focus();
    if (onClose) onClose();
  };
  const onKey = (e) => {
    if (e.key === "Escape") { e.stopPropagation(); close(); }
  };
  const modal = h("div", { class: "modal" + (wide ? " wide" : ""), role: "dialog", "aria-modal": "true", "aria-label": title },
    h("div", { class: "modal-head" }, h("h2", { text: title }),
      h("button", { class: "btn btn-ghost", onclick: close, "aria-label": "Close" }, "✕")),
    h("div", { class: "modal-body" }, content),
    actions.length ? h("div", { class: "modal-foot" }, actions) : null);
  const backdrop = h("div", { class: "backdrop", onpointerdown: (e) => { if (e.target === backdrop) close(); } }, modal);
  document.body.append(backdrop);
  document.addEventListener("keydown", onKey, true);
  const focusable = modal.querySelector("input, textarea, .modal-body button");
  (focusable || modal).focus();
  return { close, el: modal };
}