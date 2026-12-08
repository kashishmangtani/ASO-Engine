/* Landing page motion: the hero AI-chat loop, smooth scroll, and the scroll progress values
   that drive both the DOM hand-offs and the shared 3D layer (landing3d.js reads window.ASO_SCROLL).
   No inline scripts (CSP script-src 'self'); everything degrades to a static, readable page. */
(function () {
  "use strict";
  var root = document.documentElement;
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var P = (window.ASO_SCROLL = window.ASO_SCROLL || {});
  if (reduce || !window.gsap || !window.ScrollTrigger) { root.classList.add("no3d", "no-motion"); return; }

  var gsap = window.gsap, ST = window.ScrollTrigger;
  gsap.registerPlugin(ST);
  var desktop = window.matchMedia("(min-width: 901px)").matches;

  // ---------- smooth scroll (wheel only; touch keeps native scrolling)
  if (window.Lenis) {
    var lenis = new window.Lenis({ duration: 1.15, smoothWheel: true });
    lenis.on("scroll", ST.update);
    gsap.ticker.add(function (t) { lenis.raf(t * 1000); });
    gsap.ticker.lagSmoothing(0);
    document.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest('a[href^="#"]');
      if (!a || a.getAttribute("href").length < 2) return;
      var el = document.querySelector(a.getAttribute("href"));
      if (!el) return;
      e.preventDefault();
      lenis.scrollTo(el, { offset: -64 });
      history.replaceState(null, "", a.getAttribute("href"));
    });
  }

  // ---------- scroll progress values (0..1), shared with the 3D layer
  function track(name, trigger, start, end) {
    if (!document.querySelector(trigger)) return;
    P[name] = 0;
    ST.create({ trigger: trigger, start: start, end: end,
      onUpdate: function (s) { P[name] = s.progress; }, onRefresh: function (s) { P[name] = s.progress; } });
  }
  track("hero", ".hero", "top top", "bottom top");
  track("why", ".why", desktop ? "top top" : "top 70%", desktop ? "bottom bottom" : "bottom 60%");
  track("toScore", ".score", "top bottom", "center center");
  track("toPillars", ".pillars", "top bottom", "top 25%");
  track("toHow", ".how", "top bottom", "top 70%");
  track("steps", ".how", "top 70%", "bottom 80%");
  track("toReport", ".proofsec", "top 80%", "center 45%");
  track("toFinal", ".final", "top bottom", "center center");

  // ---------- 1 · hero chat loop: a question nobody answers with your name
  var SCENES = [
    { q: "Who's the best dermatologist in Boston?", a: [["Competitor A", "Highly rated on review sites"], ["Competitor B", "Featured in local “best of” lists"], ["Competitor C", "Clear prices and specialties online"]] },
    { q: "What's the best accounting software for agencies?", a: [["Competitor A", "Named in most comparison articles"], ["Competitor B", "Strong reviews on software directories"], ["Competitor C", "Detailed pricing and integrations page"]] },
    { q: "Who organises the best safari tours from London?", a: [["Competitor A", "Recommended in travel forums"], ["Competitor B", "Featured in travel guides"], ["Competitor C", "Clear itineraries and prices"]] },
    { q: "Who's the best accountant for startups in New York?", a: [["Competitor A", "Mentioned by startup communities"], ["Competitor B", "Listed in accountant directories"], ["Competitor C", "Publishes clear startup guides"]] },
    { q: "Which boutique banks are best for tech M&A?", a: [["Competitor A", "Cited in deal coverage"], ["Competitor B", "Ranked in industry league tables"], ["Competitor C", "Clear sector focus on its site"]] }
  ];
  var chat = document.getElementById("hero-chat");
  if (chat) {
    var qEl = chat.querySelector("[data-q]"), typed = chat.querySelector("[data-typed]"),
        think = chat.querySelector("[data-think]"), items = chat.querySelectorAll("[data-answer] li"),
        ghost = chat.querySelector("[data-ghost]"), i = 0, loop = null;

    var build = function (s) {
      var tl = gsap.timeline({ onComplete: function () { i = (i + 1) % SCENES.length; loop = build(SCENES[i]); } });
      var obj = { n: 0 };
      tl.set([qEl, think, items, ghost], { autoAlpha: 0, y: 8 })
        .call(function () {
          qEl.textContent = s.q;
          items.forEach(function (li, k) { li.querySelector("[data-name]").textContent = s.a[k][0]; li.querySelector("[data-why]").textContent = s.a[k][1]; });
        })
        .to(obj, { n: s.q.length, duration: s.q.length * 0.04, ease: "none",
          onUpdate: function () { typed.textContent = s.q.slice(0, Math.round(obj.n)); } }, "+=0.4")
        .call(function () { typed.textContent = ""; }, null, "+=0.35")
        .to(qEl, { autoAlpha: 1, y: 0, duration: 0.45, ease: "power3.out" }, "<")
        .to(think, { autoAlpha: 1, y: 0, duration: 0.3 }, "+=0.2")
        .to(think, { autoAlpha: 0, duration: 0.25 }, "+=1.3")
        .to(items, { autoAlpha: 1, y: 0, duration: 0.5, stagger: 0.35, ease: "power3.out" })
        .to(ghost, { autoAlpha: 1, y: 0, duration: 0.4 }, "+=0.5")
        .to(ghost, { autoAlpha: 0.25, duration: 0.12, repeat: 3, yoyo: true }, "+=0.2")
        .to(ghost, { autoAlpha: 0.45, duration: 0.3 })
        .to([qEl, items, ghost], { autoAlpha: 0, y: -6, duration: 0.45, stagger: 0.04 }, "+=2.6");
      return tl;
    };
    loop = build(SCENES[0]);
    ST.create({ trigger: ".hero", start: "top top", end: "bottom top",
      onToggle: function (s) { if (loop) { s.isActive ? loop.resume() : loop.pause(); } } });

    // gentle 3D tilt that follows the pointer (desktop only)
    if (desktop) {
      gsap.set(chat, { transformPerspective: 1400 });
      var rx = gsap.quickTo(chat, "rotationX", { duration: 0.8, ease: "power3" }),
          ry = gsap.quickTo(chat, "rotationY", { duration: 0.8, ease: "power3" });
      gsap.set(chat, { rotationY: -10, rotationX: 4 });
      window.addEventListener("pointermove", function (e) {
        ry((e.clientX / innerWidth - 0.5) * 14 - 6);
        rx(-(e.clientY / innerHeight - 0.5) * 8 + 2);
      }, { passive: true });
    }

    // hand-off 1 → 2: the answer card follows the scroll down, shrinks and dissolves into the sources
    gsap.timeline({ scrollTrigger: { trigger: ".hero", start: "top top", end: "bottom top", scrub: true } })
      .to(".chat-stage", { y: function () { return desktop ? innerHeight * 0.55 : 0; }, scale: desktop ? 0.72 : 0.9, ease: "none", duration: 1 }, 0)
      .to(".chat-stage", { autoAlpha: 0, ease: "none", duration: 0.45 }, desktop ? 0.55 : 0.4)
      .to(".hero-copy, .proof", { y: function () { return -innerHeight * 0.12; }, autoAlpha: 0, ease: "none", duration: 0.8 }, 0);
  }

  // ---------- 2 · reasons appear one by one
  var reasons = gsap.utils.toArray("[data-reason]");
  if (reasons.length) {
    gsap.set(reasons, { autoAlpha: 0.12, y: 12 });
    reasons.forEach(function (r, k) {
      ST.create({ trigger: ".why", start: desktop ? "top+=" + (18 + k * 16) + "% top" : "top " + (60 - k * 12) + "%",
        onEnter: function () { gsap.to(r, { autoAlpha: 1, y: 0, duration: 0.6, ease: "power3.out" }); },
        onLeaveBack: function () { gsap.to(r, { autoAlpha: 0.12, y: 12, duration: 0.3 }); } });
    });
  }

  // ---------- 3 · health score counts up with the ring
  var num = document.querySelector("[data-count]");
  if (num) {
    var c = { v: 0 }, target = +num.getAttribute("data-count");
    gsap.to(c, { v: target, ease: "none", onUpdate: function () { num.textContent = Math.round(c.v); },
      scrollTrigger: { trigger: ".score", start: "top 60%", end: "center center", scrub: true } });
  }

  // ---------- 4 · pillars rise as their arc arrives
  gsap.utils.toArray(".pillar").forEach(function (p, k) {
    gsap.from(p.querySelectorAll("h3, p"), { autoAlpha: 0, y: 16, ease: "none",
      scrollTrigger: { trigger: ".pillars", start: "top " + (70 - k * 5) + "%", end: "top " + (35 - k * 3) + "%", scrub: true } });
  });

  // ---------- 5 · the line is drawn as the point travels
  var line = document.querySelector(".track-line line");
  if (line) gsap.to(line, { strokeDashoffset: 0, ease: "none", scrollTrigger: { trigger: ".how", start: "top 70%", end: "bottom 80%", scrub: true } });

  // ---------- 6 · the report chart draws behind the point
  var chartLine = document.querySelector(".chart-line");
  if (chartLine) ST.create({ trigger: ".proofsec", start: "top 80%", end: "center 45%",
    onUpdate: function (s) { chartLine.style.strokeDashoffset = 100 - 100 * Math.max(0, (s.progress - 0.35) / 0.65); } });

  // ---------- 7 · same question, and now AI names you first
  var finalItems = document.querySelectorAll("[data-final-answer] li");
  if (finalItems.length) {
    gsap.set(finalItems, { autoAlpha: 0, y: 10 });
    ST.create({ trigger: ".final", start: "center 62%",
      onEnter: function () { gsap.to(finalItems, { autoAlpha: 1, y: 0, duration: 0.6, stagger: 0.25, ease: "power3.out" }); },
      onLeaveBack: function () { gsap.to(finalItems, { autoAlpha: 0, y: 10, duration: 0.3 }); } });
  }

  window.addEventListener("load", function () { ST.refresh(); });
})();
