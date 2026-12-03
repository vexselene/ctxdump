// Runs before the page is drawn, so a dark theme never flashes white. app.js takes over afterwards.
(function () {
  var pref = null;
  try { pref = window.localStorage.getItem("ctxdump-theme"); } catch (e) { /* storage may be blocked */ }
  var dark = pref === "dark" || (pref !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
})();