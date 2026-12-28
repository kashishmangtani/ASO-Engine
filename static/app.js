/* Shared page behaviour. Replaces inline event handlers so the Content-Security-Policy
   can forbid inline scripts (script-src 'self'). Uses data attributes only. */
(function () {
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!(f instanceof HTMLFormElement)) return;
    var msg = f.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
    var busy = f.getAttribute("data-busy");
    if (busy) {
      var b = f.querySelector("button[type=submit], button:not([type])");
      if (b) { b.disabled = true; b.textContent = busy; }
    }
  });
  document.addEventListener("change", function (e) {
    var el = e.target;
    if (el && el.hasAttribute && el.hasAttribute("data-autosubmit") && el.form) el.form.submit();
  });
  /* Pricing: Monthly / Half-yearly / Yearly switch. Every price is rendered by the server;
     this only shows the chosen period and updates which plan the contact form or checkout link receives. */
  function showPeriod(period) {
    document.querySelectorAll("[data-period]").forEach(function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-period") === period ? "true" : "false");
    });
    document.querySelectorAll("[data-period-show]").forEach(function (el) {
      el.hidden = el.getAttribute("data-period-show") !== period;
    });
    document.querySelectorAll("[data-plan-" + period + "]").forEach(function (el) {
      el.setAttribute("data-plan", el.getAttribute("data-plan-" + period));
    });
    document.querySelectorAll("[data-href-" + period + "]").forEach(function (el) {
      el.setAttribute("href", el.getAttribute("data-href-" + period));
    });
  }
  document.querySelectorAll("[data-period-switch]").forEach(function (s) { s.hidden = false; });

  document.addEventListener("click", function (e) {
    var period = e.target.closest && e.target.closest("[data-period]");
    if (period) { showPeriod(period.getAttribute("data-period")); return; }
    var el = e.target.closest && e.target.closest("[data-print],[data-copy],[data-plan]");
    if (!el) return;
    if (el.hasAttribute("data-print")) { window.print(); return; }
    if (el.hasAttribute("data-plan")) {
      var plan = document.getElementById("plan");
      if (plan) plan.value = el.getAttribute("data-plan");
      return;
    }
    var src = document.getElementById(el.getAttribute("data-copy"));
    if (!src) return;
    var text = ("value" in src) ? src.value : src.innerText;
    var select = function () { if ("select" in src) { src.select(); } else { window.getSelection().selectAllChildren(src); } };
    var done = function () { el.textContent = "Copied ✓"; };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, select);
    } else { select(); }
  });
  /* Report JavaScript errors from our own scripts (not browser extensions) to /client-errors:
     at most 5 per page view, only these capped fields (core/views_telemetry.py). */
  var reported = 0;
  function reportError(message, source, line, column) {
    if (reported >= 5 || !window.fetch) return;
    var origin = window.location.origin;
    if (!source || source.indexOf(origin + "/static/") !== 0) return;
    reported += 1;
    var body = JSON.stringify({
      message: String(message || "Error").slice(0, 300),
      source: source.slice(origin.length).split(/[?#]/)[0].slice(0, 150),
      line: line || 0, column: column || 0,
      page: window.location.pathname.slice(0, 150)
    });
    try {
      window.fetch("/client-errors", { method: "POST", body: body, keepalive: true, credentials: "omit",
        headers: { "Content-Type": "application/json" } }).catch(function () {});
    } catch (ignored) { /* reporting must never cause another error */ }
  }
  window.addEventListener("error", function (e) {
    reportError(e.message, e.filename, e.lineno, e.colno);
  });
  window.addEventListener("unhandledrejection", function (e) {
    var reason = e.reason || {};
    var where = String(reason.stack || "").match(/(https?:\/\/[^\s)]+?):(\d+):(\d+)/);
    if (where) reportError(reason.message || reason, where[1], Number(where[2]), Number(where[3]));
  });
})();
