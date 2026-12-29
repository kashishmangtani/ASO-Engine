/* The wall: papers get pinned as they scroll into view, typewriter labels type,
   the case-file checklist ticks, and the torn "Free AI check" tab follows you
   down the page. Loaded in <head> (no defer) so the hidden start state is set
   before the first paint; without JS or with reduced motion everything is
   simply shown. Text is only ever set with textContent. */
(function () {
  var root = document.documentElement;
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var animate = !reduce && "IntersectionObserver" in window;
  if (animate) root.classList.add("js-pin");

  function typeOut(el, delay) {
    var text = el.getAttribute("data-text") || "";
    var i = 0;
    setTimeout(function step() {
      i += 1;
      el.textContent = text.slice(0, i);
      if (i < text.length) setTimeout(step, 26);
    }, delay);
  }

  function pin(el) {
    var d = parseInt(el.getAttribute("data-pin"), 10) || 0;
    el.style.setProperty("--d", d + "ms");
    el.classList.add("is-pinned");
    Array.prototype.forEach.call(el.querySelectorAll(".typed[data-text]"), function (t) { typeOut(t, d + 380); });
    Array.prototype.forEach.call(el.querySelectorAll(".checklist li"), function (li, i) {
      setTimeout(function () { li.classList.add("ticked"); }, d + 900 + i * 240);
    });
  }

  function ready() {
    if (animate) {
      Array.prototype.forEach.call(document.querySelectorAll("[data-pin] .typed"), function (t) {
        t.setAttribute("data-text", t.textContent);
        t.textContent = "";
      });
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
          if (!e.isIntersecting) return;
          // tall papers (a long report on a phone) can never be 18% visible, so a quarter screen counts too
          if (e.intersectionRatio < 0.18 && e.intersectionRect.height < window.innerHeight * 0.25) return;
          io.unobserve(e.target);
          pin(e.target);
        });
      }, { threshold: [0, 0.05, 0.1, 0.18], rootMargin: "0px 0px -6% 0px" });
      Array.prototype.forEach.call(document.querySelectorAll("[data-pin]"), function (el) { io.observe(el); });
    }

    // the torn tab: out once the hero has scrolled away, tucked in while a form is on screen
    var tab = document.querySelector("[data-follow-tab]");
    var hero = document.querySelector("[data-poster-hero]");
    if (tab && hero && "IntersectionObserver" in window) {
      var state = { hero: true, forms: 0 };
      var sync = function () { tab.classList.toggle("is-out", !state.hero && state.forms === 0); };
      new IntersectionObserver(function (es) { state.hero = es[0].isIntersecting; sync(); }).observe(hero);
      var seen = {};
      var fo = new IntersectionObserver(function (es) {
        es.forEach(function (e) { seen[e.target.id] = e.isIntersecting; });
        state.forms = Object.keys(seen).filter(function (k) { return seen[k]; }).length;
        sync();
      }, { threshold: 0.15 });
      ["check", "contact"].forEach(function (id) { var el = document.getElementById(id); if (el) fo.observe(el); });
    }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready); else ready();
})();
