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
})();
