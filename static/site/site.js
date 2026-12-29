/* Marketing pages: behaviour. No libraries, no inline scripts (the CSP blocks them). */
(function () {
  "use strict";
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const ease = (t) => t * t * (3 - 2 * t);
  const span = (p, start, end) => ease(clamp((p - start) / (end - start)));

  /* Header: hairline once the page scrolls; menu button on phones */
  const header = document.querySelector("[data-header]");
  const menuBtn = document.querySelector("[data-menu-btn]");
  const nav = document.querySelector("[data-nav]");
  menuBtn?.addEventListener("click", () => {
    const open = nav.classList.toggle("open");
    menuBtn.setAttribute("aria-expanded", String(open));
    menuBtn.textContent = open ? "Close" : "Menu";
  });
  nav?.addEventListener("click", (e) => {
    if (e.target.closest("a") && nav.classList.contains("open")) menuBtn.click();
  });

  /* Hero: Before / After tabs, switching once on their own unless the visitor picks one */
  const tabs = [...document.querySelectorAll("[data-demo-tab]")];
  const panels = [...document.querySelectorAll("[data-demo-panel]")];
  function showDemo(name) {
    tabs.forEach((t) => t.setAttribute("aria-selected", String(t.dataset.demoTab === name)));
    panels.forEach((p) => { p.hidden = p.dataset.demoPanel !== name; });
  }
  let autoSwitch = reduce.matches ? null : setTimeout(() => showDemo("after"), 3500);
  tabs.forEach((t) => t.addEventListener("click", () => { clearTimeout(autoSwitch); showDemo(t.dataset.demoTab); }));

  /* Hero form: carry the website down to the real free-check form */
  document.querySelector("[data-hero-check]")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const site = document.getElementById("hero-site").value.trim();
    const target = document.getElementById("check-website");
    if (site) target.value = site;
    showCheckForm();
    (site ? document.getElementById("check-email") : target).focus({ preventScroll: true });
  });

  /* "Free check" links: bring the form itself into view. On phones the section's intro sits above the form,
     so jumping to the section top would leave the website box below the fold. */
  const checkForm = document.querySelector("#check form");
  function showCheckForm(smooth = !reduce.matches) {
    checkForm?.scrollIntoView({ block: "center", behavior: smooth ? "smooth" : "auto" });
  }
  if (checkForm) {
    document.querySelectorAll('a[href="#check"]').forEach((a) => a.addEventListener("click", (e) => {
      e.preventDefault();
      document.querySelector("[data-nav]")?.classList.remove("open");
      history.replaceState(null, "", "#check");
      showCheckForm();
    }));
    if (location.hash === "#check") window.addEventListener("load", () => showCheckForm(false), { once: true });
  }

  /* Pricing: USD / INR, starting from the currency the server chose (saved choice, else the visitor's country).
     Each button is also a ?cur= link: without JavaScript it reloads the page, and the server remembers the choice. */
  const currencyBtns = [...document.querySelectorAll("[data-currency]")];
  /* Billing period (monthly / half-yearly / yearly) together with the currency */
  const PERIODS = ["monthly", "half_yearly", "yearly"];
  const startCur = document.documentElement.dataset.cur === "inr" ? "inr" : "usd";
  const priceState = { cur: startCur, per: "monthly" };
  const periodKey = (per) => "href" + per.split("_").map((w) => w[0].toUpperCase() + w.slice(1)).join("");
  function applyPrices() {
    document.querySelectorAll("[data-href-monthly]").forEach((a) => {
      const href = a.dataset[periodKey(priceState.per)];
      if (PERIODS.includes(priceState.per) && href) a.href = href;
    });
    document.querySelectorAll("[data-cur]:not(html)").forEach((el) => {
      el.hidden = el.dataset.cur !== priceState.cur || (el.dataset.per !== undefined && el.dataset.per !== priceState.per);
    });
  }
  currencyBtns.forEach((btn) => btn.addEventListener("click", (e) => {
    e.preventDefault();
    priceState.cur = btn.dataset.currency === "inr" ? "inr" : "usd";
    currencyBtns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.currency === priceState.cur)));
    applyPrices();
    history.replaceState(null, "", btn.href);   /* a reload or shared link keeps the currency */
  }));
  const periodBtns = [...document.querySelectorAll("[data-period]")];
  periodBtns.forEach((btn) => btn.addEventListener("click", () => {
    priceState.per = btn.dataset.period;
    periodBtns.forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
    applyPrices();
  }));
  applyPrices();

  /* Contact page: ?plan=… preselects the plan the visitor came from (only values in the list) */
  const planSelect = document.querySelector("[data-plan-select]");
  if (planSelect) {
    const wanted = new URLSearchParams(location.search).get("plan");
    if (wanted && [...planSelect.options].some((o) => o.value === wanted)) planSelect.value = wanted;
  }

  /* How it works: the stage is sticky inside a tall track; scroll progress (0 to 1) drives the scene */
  const scene = document.querySelector("[data-scene]");
  const card = scene?.querySelector("[data-card]");
  const steps = scene ? [...scene.querySelectorAll(".step")] : [];
  const dots = scene ? [...scene.querySelectorAll(".progress span")] : [];
  const claims = scene ? [...scene.querySelectorAll(".claim")] : [];
  const chips = scene ? [...scene.querySelectorAll("[data-chip]")] : [];
  const bar = scene?.querySelector("[data-bar]");
  const score = scene?.querySelector("[data-score]");
  const halo = scene?.querySelector("[data-halo]");
  const edges = [0, 0.22, 0.48, 0.74, 1.01];

  function progress() {
    const distance = scene.offsetHeight - window.innerHeight;
    return distance > 0 ? clamp(-scene.getBoundingClientRect().top / distance) : 0;
  }

  function render(p) {
    const enter = span(p, 0, 0.12);
    const settle = span(p, 0.8, 0.95);
    card.style.opacity = 0.2 + 0.8 * enter;
    card.style.transform = `translateY(${(1 - enter) * 60}px) scale(${0.92 + 0.08 * enter + 0.03 * settle})`;

    steps.forEach((step, i) => {
      const fadeIn = i === 0 ? 1 : span(p, edges[i] - 0.03, edges[i] + 0.03);
      const fadeOut = i === steps.length - 1 ? 0 : span(p, edges[i + 1] - 0.03, edges[i + 1] + 0.03);
      step.style.opacity = fadeIn * (1 - fadeOut);
      step.style.transform = `translateY(${(1 - fadeIn) * 24 - fadeOut * 24}px)`;
      step.setAttribute("aria-hidden", String(fadeIn * (1 - fadeOut) < 0.5));
      dots[i]?.classList.toggle("on", p >= edges[i] - 0.03);
    });

    claims.forEach((claim, i) => {
      const t = span(p, 0.2 + i * 0.06, 0.28 + i * 0.06);
      claim.style.opacity = t;
      claim.style.transform = `translateY(${(1 - t) * 12}px)`;
    });

    let fixed = 0;
    chips.forEach((chip, i) => {
      const start = 0.5 + i * 0.07;
      const arrive = span(p, start, start + 0.06);
      const leave = span(p, start + 0.08, start + 0.12);
      chip.style.opacity = arrive * (1 - leave);
      chip.style.transform = `translate(${(1 - arrive) * (i === 1 ? 60 : -60)}px, ${leave * -16}px)`;
      const isFixed = p >= start + 0.07;
      claims[i].classList.toggle("fixed", isFixed);
      if (isFixed) fixed += 1;
    });
    bar.style.width = `${(fixed / claims.length) * 100}%`;
    score.textContent = `${fixed} of ${claims.length}`;
    if (halo) {
      const glow = fixed / claims.length;
      halo.style.opacity = glow;
      halo.style.transform = `translate(-50%, -50%) scale(${0.6 + 0.5 * glow})`;
    }
  }

  function showFinal() {
    [card, ...steps, ...claims, ...chips].forEach((el) => { el.removeAttribute("style"); el.removeAttribute("aria-hidden"); });
    claims.forEach((c) => c.classList.add("fixed"));
    bar.style.width = "100%";
    score.textContent = `${claims.length} of ${claims.length}`;
  }

  let queued = false;
  function onScroll() {
    header?.classList.toggle("scrolled", window.scrollY > 8);
    if (!scene || queued || reduce.matches) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; render(progress()); });
  }
  function start() {
    if (!scene) return;
    if (reduce.matches) showFinal(); else render(progress());
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", onScroll);
  reduce.addEventListener("change", start);


  /* Theme: dark / light switch, remembered on this device (theme.js applies it before paint) */
  /* Two switches share this: the header button, and on narrow phones a row in the menu. */
  const themeBtns = [...document.querySelectorAll("[data-theme-btn]")];
  function labelTheme() {
    const dark = document.documentElement.getAttribute("data-theme") !== "light";
    themeBtns.forEach((b) => b.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode"));
  }
  themeBtns.forEach((b) => b.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("tnl-theme", next); } catch (e) { /* private mode: the choice lasts this visit */ }
    labelTheme();
  }));
  labelTheme();

  /* Hero headline: each word rises out of a mask, one after another */
  const headline = document.querySelector("[data-split]");
  if (headline && !reduce.matches) {
    let i = 0;
    const wrapWords = (node) => {
      [...node.childNodes].forEach((child) => {
        if (child.nodeType === Node.TEXT_NODE) {
          const frag = document.createDocumentFragment();
          child.textContent.split(/(\s+)/).forEach((part) => {
            if (!part) return;
            if (/^\s+$/.test(part)) { frag.appendChild(document.createTextNode(part)); return; }
            const outer = document.createElement("span");
            outer.className = "word";
            const inner = document.createElement("span");
            inner.textContent = part;
            inner.style.transitionDelay = `${120 + i * 70}ms`;
            i += 1;
            outer.appendChild(inner);
            frag.appendChild(outer);
          });
          child.replaceWith(frag);
        } else if (child.nodeType === Node.ELEMENT_NODE) {
          /* keep styled words (the gold gradient) whole: the gradient needs its text unsplit */
          const outer = document.createElement("span");
          outer.className = "word";
          const inner = document.createElement("span");
          inner.style.transitionDelay = `${120 + i * 70}ms`;
          i += 1;
          child.replaceWith(outer);
          inner.appendChild(child);
          outer.appendChild(inner);
        }
      });
    };
    headline.setAttribute("aria-label", headline.textContent.replace(/\s+/g, " ").trim());
    wrapWords(headline);
    headline.querySelectorAll(".word").forEach((w) => w.setAttribute("aria-hidden", "true"));
    requestAnimationFrame(() => requestAnimationFrame(() => headline.classList.add("in")));
  }

  /* Scroll reveal: elements fade up as they enter; items in a group follow each other */
  document.querySelectorAll("[data-reveal-group]").forEach((group) => {
    [...group.querySelectorAll("[data-reveal]")].forEach((el, i) => el.style.setProperty("--d", `${i * 110}ms`));
  });
  const heroReveals = document.querySelectorAll(".hero [data-reveal]");
  heroReveals.forEach((el, i) => el.style.setProperty("--d", `${500 + i * 120}ms`));
  /* the hero is on screen at load: play its entrance straight away */
  requestAnimationFrame(() => requestAnimationFrame(() => heroReveals.forEach((el) => el.classList.add("in"))));
  const revealables = document.querySelectorAll(".band [data-reveal], .cta-band [data-reveal], [data-draw-mark]");
  if (reduce.matches || !("IntersectionObserver" in window)) {
    revealables.forEach((el) => el.classList.add("in", "drawn"));
  } else {
    const io = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add(entry.target.hasAttribute("data-draw-mark") ? "drawn" : "in");
        io.unobserve(entry.target);
      });
    }, { rootMargin: "0px 0px -10% 0px", threshold: 0.12 });
    revealables.forEach((el) => io.observe(el));
  }

  /* Spotlight: a soft gold light follows the pointer across cards (mouse only) */
  const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)");
  document.querySelectorAll("[data-spotlight]").forEach((el) => {
    el.addEventListener("pointermove", (e) => {
      if (!finePointer.matches) return;
      const r = el.getBoundingClientRect();
      el.style.setProperty("--mx", `${e.clientX - r.left}px`);
      el.style.setProperty("--my", `${e.clientY - r.top}px`);
    });
  });

  /* Hero demo: a gentle 3D tilt toward the pointer (mouse only, off for reduced motion) */
  const tilt = document.querySelector("[data-tilt]");
  if (tilt) {
    tilt.addEventListener("pointermove", (e) => {
      if (!finePointer.matches || reduce.matches) return;
      const r = tilt.getBoundingClientRect();
      const x = (e.clientX - r.left) / r.width - 0.5;
      const y = (e.clientY - r.top) / r.height - 0.5;
      tilt.style.transform = `perspective(1200px) rotateY(${x * 6}deg) rotateX(${-y * 6}deg)`;
    });
    tilt.addEventListener("pointerleave", () => { tilt.style.transform = ""; });
  }


  /* Results: when the example report comes into view, each ranking climbs from last month's position */
  const report = document.querySelector("[data-report]");
  const ranks = report ? [...report.querySelectorAll("[data-rank-to]")] : [];
  function climb() {
    const start = performance.now();
    const duration = 1400;
    const step = (now) => {
      const t = ease(clamp((now - start) / duration));
      ranks.forEach((el) => {
        const from = Number(el.dataset.rankFrom);
        const to = Number(el.dataset.rankTo);
        el.textContent = `#${Math.round(from + (to - from) * t)}`;
      });
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  if (report && !reduce.matches && "IntersectionObserver" in window) {
    ranks.forEach((el) => { el.textContent = `#${el.dataset.rankFrom}`; });
    const ro = new IntersectionObserver((entries) => {
      if (!entries.some((e) => e.isIntersecting)) return;
      ro.disconnect();
      setTimeout(climb, 350);
    }, { threshold: 0.35 });
    ro.observe(report);
  }

  /* How it works video: loops continuously; the source follows the theme.
     Visitors who turned on "reduce motion" in their system settings see the still of the finished answer. */
  const howVideo = document.querySelector("[data-how-video]");
  if (howVideo) {
    const themeKey = () => (document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark");
    const play = () => { if (!reduce.matches) howVideo.play().catch(() => {}); };
    const phone = window.matchMedia("(max-width: 640px)");
    const setSource = () => {
      const key = (themeKey() === "light" ? "Light" : "Dark") + (phone.matches ? "Portrait" : "");
      const src = howVideo.dataset["src" + key];
      if (howVideo.getAttribute("src") === src) return;
      const at = howVideo.currentTime || 0;
      howVideo.closest(".video-frame")?.classList.toggle("video-frame--portrait", phone.matches);
      howVideo.poster = howVideo.dataset["poster" + key];
      howVideo.src = src;
      howVideo.addEventListener("loadeddata", () => {
        if (at > 0) howVideo.currentTime = Math.min(at, (howVideo.duration || at) - 0.05);
        play();
      }, { once: true });
    };
    if (reduce.matches) howVideo.removeAttribute("autoplay");
    /* The video (about 1.5 MB) and its still load only when the visitor scrolls near it. */
    const begin = () => {
      setSource();
      play();
      reduce.addEventListener("change", () => (reduce.matches ? howVideo.pause() : play()));
      phone.addEventListener("change", setSource);
      new MutationObserver(setSource).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    };
    if ("IntersectionObserver" in window) {
      const near = new IntersectionObserver((entries) => {
        if (entries.some((e) => e.isIntersecting)) { near.disconnect(); begin(); }
      }, { rootMargin: "800px 0px" });
      near.observe(howVideo);
    } else {
      begin();
    }
  }

  /* The 3D layer (web3d.js) loads after the page itself, so the text and forms never wait for it. It is skipped
     when the visitor asked to save data or is on a very slow connection; the page looks complete without it. */
  const web3dSrc = document.body.dataset.web3dSrc;
  const conn = navigator.connection || {};
  if (web3dSrc && document.querySelector("[data-web3d]") && !conn.saveData && !/(^|-)2g$/.test(conn.effectiveType || "")) {
    const load3d = () => {
      const s = document.createElement("script");
      s.src = web3dSrc;
      s.async = true;
      document.head.appendChild(s);
    };
    if (document.readyState === "complete") load3d();
    else window.addEventListener("load", load3d, { once: true });
  }

  start();
  onScroll();
})();
