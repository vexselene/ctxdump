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

// The sign-in link carries a one-time code in the fragment. Trade it for a session token and
// remove it from the address bar straight away.
export async function signIn() {
  const m = /code=([A-Za-z0-9_-]+)/.exec(location.hash);
  if (m) {
    history.replaceState(null, "", location.pathname + location.search);
    let r;
    try {
      r = await fetch("/api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: m[1] }),
      });
    } catch {
      throw new ApiError("Could not reach ctxdump. It may have stopped.", 0);
    }
    if (!r.ok) {
      throw new ApiError("This link has expired or was already used. Start ctxdump again, or use \"New window\" in Settings from a tab that is already open.", 401);
    }
    sessionStorage.setItem(KEY, (await r.json()).token);
  }
  if (!sessionStorage.getItem(KEY)) {
    throw new ApiError("Not signed in. Start ctxdump with --gui and open the link it prints.", 401);
  }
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