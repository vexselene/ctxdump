// Talking to the local ctxdump server. Everything here is plain fetch; there is no framework.
const KEY = "ctxdump-token";

export class ApiError extends Error {
  constructor(message, status = 400) {
    super(message);
    this.status = status;
  }
}

let authLost = () => {};
export const setAuthLostHandler = (fn) => { authLost = fn; };

const query = (params) => {
  const s = new URLSearchParams(params || {}).toString();
  return s ? "?" + s : "";
};

async function request(method, path, body) {
  const headers = {};
  const token = sessionStorage.getItem(KEY);
  if (token) headers.Authorization = "Bearer " + token;
  let payload;
  if (method === "POST") {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body || {});
  }
  let r;
  try {
    r = await fetch(path, { method, headers, body: payload });
  } catch {
    throw new ApiError("Lost the connection to ctxdump. It may have stopped.", 0);
  }
  let data = null;
  try { data = await r.json(); } catch { /* no body */ }
  if (!r.ok) {
    if (r.status === 401) authLost();
    throw new ApiError((data && data.error) || `Request failed (${r.status})`, r.status);
  }
  return data;
}

export const get = (path, params) => request("GET", path + query(params));
export const post = (path, body) => request("POST", path, body);

// Trade a one-time code for this tab's own session token.
async function exchangeCode(code) {
  let r;
  try {
    r = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    });
  } catch {
    throw new ApiError("Could not reach ctxdump. It may have stopped.", 0);
  }
  if (!r.ok) {
    throw new ApiError("This link has expired or was already used. Start ctxdump again, or use \"Duplicate tab\" or \"New blank tab\" in Settings from a tab that is already open.", 401);
  }
  sessionStorage.setItem(KEY, (await r.json()).token);
}

// Each browser tab must own its session, because a session is a workspace (its own project and choices).
// A browser's "Duplicate tab" copies sessionStorage, so two live tabs could end up sharing one. A lock
// that lives exactly as long as the tab tells them apart; the later tab asks for a workspace of its own.
async function ownSession() {
  if (!navigator.locks) return; // older browsers, or an insecure address: nothing to check with
  const name = "ctxdump-" + sessionStorage.getItem(KEY).slice(0, 24);
  const free = await new Promise((resolve) => {
    navigator.locks.request(name, { ifAvailable: true }, (lock) => {
      resolve(!!lock);
      return lock ? new Promise(() => {}) : undefined; // held until this tab closes
    });
  });
  if (free) return;
  const { code } = await post("/api/new_link", { duplicate: true });
  await exchangeCode(code);
  await ownSession();
}

// The sign-in link carries a one-time code in the fragment. Trade it for a session token and
// remove it from the address bar straight away.
export async function signIn() {
  const m = /code=([A-Za-z0-9_-]+)/.exec(location.hash);
  if (m) {
    history.replaceState(null, "", location.pathname + location.search);
    await exchangeCode(m[1]);
  }
  if (!sessionStorage.getItem(KEY)) {
    throw new ApiError("Not signed in. Start ctxdump with --gui and open the link it prints.", 401);
  }
  await ownSession();
}

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Slow operations are jobs on the server. Poll until one is no longer running.
export async function waitJob(id, onProgress) {
  for (;;) {
    const job = await get("/api/job", { id });
    if (job.status !== "running") return job;
    if (onProgress) onProgress(job);
    await sleep(120);
  }
}

export const cancelJob = (id) => post("/api/cancel", { id });