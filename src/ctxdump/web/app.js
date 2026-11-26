// Bring-up page: proves the login flow works in a real browser. The full UI replaces this.
(async () => {
  const status = document.getElementById("status");
  const out = document.getElementById("out");
  try {
    const m = /code=([A-Za-z0-9_-]+)/.exec(location.hash);
    if (m) {
      const r = await fetch("/api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: m[1] }),
      });
      if (!r.ok) throw new Error("This link has expired. Start ctxdump again.");
      sessionStorage.setItem("ctxdump-token", (await r.json()).token);
      history.replaceState(null, "", location.pathname);
    }
    const token = sessionStorage.getItem("ctxdump-token");
    if (!token) throw new Error("Not signed in. Start ctxdump with --gui and use the link it prints.");
    const r = await fetch("/api/state", { headers: { Authorization: "Bearer " + token } });
    if (!r.ok) throw new Error("Session expired. Start ctxdump again.");
    status.textContent = "Connected.";
    out.textContent = JSON.stringify(await r.json(), null, 2);
  } catch (e) {
    status.textContent = String(e.message || e);
  }
})();