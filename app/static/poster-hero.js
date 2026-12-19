/* "Missing" poster hero: intro animation, live business name, tear-off tabs,
   scroll peel and PNG download. No inline scripts (CSP); text is only ever set
   with textContent or canvas fillText, never as HTML. */
(function () {
  var hero = document.querySelector("[data-poster-hero]");
  if (!hero) return;
  var $ = function (s) { return hero.querySelector(s); };
  var $$ = function (s) { return Array.prototype.slice.call(hero.querySelectorAll(s)); };
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  var clamp = function (x, a, b) { return Math.min(b === undefined ? 1 : b, Math.max(a || 0, x)); };
  var lerp = function (a, b, p) { return a + (b - a) * p; };
  var prog = function (t, a, b) { return clamp((t - a) / (b - a)); };
  var io = function (p) { return p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2; };
  var out = function (p) { return 1 - Math.pow(1 - p, 3); };
  var inn = function (p) { return p * p * p; };
  var spring = function (dt, f, z) {            // closed-form step response, damping z >= 0.72
    if (dt <= 0) return 0;
    var w = 2 * Math.PI * f, wd = w * Math.sqrt(1 - z * z);
    return 1 - Math.exp(-z * w * dt) * (Math.cos(wd * dt) + (z * w / wd) * Math.sin(wd * dt));
  };
  var clean = function (s, n) { return String(s || "").replace(/[^\p{L}\p{N} &'.\-]/gu, "").replace(/\s+/g, " ").trim().slice(0, n); };

  /* ---------- scale the 600x860 artboard to its column ---------- */
  var stage = $(".poster-stage"), scaler = $(".poster-scale");
  var fit = function () { scaler.style.setProperty("--s", String(stage.clientWidth / 600)); };
  fit();
  if (window.ResizeObserver) new ResizeObserver(fit).observe(stage); else window.addEventListener("resize", fit);

  /* ---------- elements ---------- */
  var poster = $(".poster"), shadow = $(".shadow"), missing = $(".missing span"), stamp = $(".stamp");
  var frame = $(".frame"), q = $(".qmark"), caret = $(".caret");
  var shop = $$(".shop path");
  var staples = $$(".staple");
  var typed = $$("[data-type]").map(function (el, i) {
    return { el: el, text: el.textContent, t0: [1.5, 1.7, 2.3, 2.9, 3.5][i] || 2, cps: i === 1 ? 26 : 46 };
  });
  var nameEl = $(".pname-t"), nameInput = document.getElementById("poster-name");
  var DEFAULT_NAME = nameEl.textContent;
  var tabs = $$(".tab").map(function (el, i) { return { el: el, ph: i * 1.7, torn: -1 }; });

  var setNameSize = function (name) {
    nameEl.parentNode.style.fontSize = (name.length > 18 ? Math.max(28, 50 * 18 / name.length) : 50) + "px";
  };
  var userName = "";
  var currentName = function () { return userName ? userName.toUpperCase() : DEFAULT_NAME; };

  /* ---------- one frame: intro time t (s), scroll progress p (0..1), now (s) ---------- */
  var T_END = 5;
  function render(t, p, now) {
    // intro
    var s = spring(t, 2.4, 0.76);
    var x = lerp(-50, 0, s), y = lerp(-40, 0, s), rot = lerp(-9, -2, s), sc = lerp(1.12, 1, s);
    // scroll peel: bottom staples give, poster swings, then falls off the wall
    var give = prog(p, 0.04, 0.2), fall = prog(p, 0.28, 0.85);
    rot += 4 * io(prog(p, 0.04, 0.35)) + 16 * inn(fall);
    y += 1000 * inn(fall); x += 90 * inn(fall);
    poster.style.opacity = String(clamp(t / 0.12));
    poster.style.transform = "translate(" + x + "px," + y + "px) rotate(" + rot + "deg) scale(" + sc + ")";
    shadow.style.transform = "translate(" + (6 * (1 - s) + 18 * fall) + "px," + (10 * (1 - s) + 30 * fall) + "px)";

    staples.forEach(function (el, i) {
      var at = 0.35 + i * 0.07, k = spring(t - at, 4, 0.75);
      var gone = i >= 2 ? give : prog(p, 0.24, 0.32);
      el.style.opacity = String((t > at ? 1 : 0) * (1 - gone));
      el.style.transform = "translateY(" + (-40 * gone) + "px) rotate(" + ([-4, 3, 2, -3][i] + 40 * gone) + "deg) scale(" + lerp(1.8, 1, k) + ")";
    });

    missing.style.transform = "translateY(" + (1 - spring(t - 0.4, 2, 0.8)) * 105 + "%)";
    frame.style.strokeDashoffset = String(1000 * (1 - io(prog(t, 0.7, 1.2))));
    shop.forEach(function (el, i) { el.style.strokeDashoffset = String(100 * (1 - out(prog(t, 0.8 + i * 0.1, 1.2 + i * 0.1)))); });
    var qs = spring(t - 1.5, 3, 0.74);
    q.style.opacity = t > 1.5 ? "1" : "0";
    q.setAttribute("transform", "translate(275 162) scale(" + qs + ") translate(-275 -162)");

    typed.forEach(function (o) {
      var text = o.el === nameEl ? currentName() : o.text;
      var n = (o.el === nameEl && userName) ? text.length : clamp(Math.floor((t - o.t0) * o.cps), 0, text.length);
      var v = text.slice(0, n);
      if (o.el.textContent !== v) o.el.textContent = v;
    });
    var typingName = t > 1.65 && t < 2.6 && !userName;
    caret.style.opacity = typingName && Math.floor(t * 4) % 2 === 0 ? "1" : "0";

    var st = spring(t - 4.2, 3.2, 0.74);
    stamp.style.opacity = String(t > 4.2 ? clamp((t - 4.2) / 0.06) : 0);
    stamp.style.transform = "rotate(" + lerp(-14, -7, st) + "deg) scale(" + lerp(1.7, 1, st) + ")";

    // a gust passes over the tabs every 7 s once the intro has settled; torn tabs fall away
    var g = t > T_END && !reduce ? ((t - T_END) % 7) / 1.3 : 1;
    tabs.forEach(function (tb, i) {
      if (tb.torn >= 0) {
        var k = clamp((now - tb.torn) / 0.9);
        tb.el.style.transform = "translate(" + 60 * out(k) + "px," + (14 + 420 * inn(k)) + "px) rotate(" + (30 * io(k)) + "deg)";
        tb.el.style.opacity = String(1 - prog(k, 0.7, 1));
        return;
      }
      var local = clamp(g * 1.6 - i * 0.08), env = Math.sin(Math.PI * local);
      tb.el.style.transform = "rotate(" + env * 6 * Math.sin(t * 13 + tb.ph) + "deg)";
    });
  }

  /* ---------- clock ---------- */
  var start = performance.now() / 1000, visible = true, running = false;
  var wide = window.matchMedia ? window.matchMedia("(min-width: 901px)") : { matches: true };
  var scrollP = function () {
    if (reduce || !wide.matches) return 0;   // on phones the poster sits above the copy: no fall
    var r = hero.getBoundingClientRect();
    return clamp(-r.top / (r.height * 0.75));
  };
  function tick() {
    var now = performance.now() / 1000;
    render(reduce ? 99 : now - start, scrollP(), now);
    if (visible && !reduce) requestAnimationFrame(tick); else running = false;
  }
  function wake() { if (!running) { running = true; requestAnimationFrame(tick); } }
  if (window.IntersectionObserver) {
    new IntersectionObserver(function (es) { visible = es[0].isIntersecting; if (visible) wake(); }).observe(hero);
  }
  render(reduce ? 99 : 0, 0, start);
  if (!reduce) wake();

  /* ---------- live name ---------- */
  if (nameInput) {
    nameInput.addEventListener("input", function () {
      userName = clean(nameInput.value, 28);
      setNameSize(currentName());
      if (reduce || !running) render(reduce ? 99 : performance.now() / 1000 - start, scrollP(), performance.now() / 1000);
    });
  }

  /* ---------- pass the name to the free-check form ---------- */
  var prefill = function () {
    var f = document.getElementById("check-name");
    if (f && userName && !f.value) f.value = userName;
  };
  // delegated: some [data-prefill] links (the follow tab) come after this script in the page
  document.addEventListener("click", function (e) {
    if (e.target.closest && e.target.closest("[data-prefill]")) prefill();
  });
  tabs.forEach(function (tb) {
    tb.el.addEventListener("click", function () {
      if (tb.torn < 0) tb.torn = performance.now() / 1000;
      prefill();
      wake();
      var target = document.getElementById("check");
      setTimeout(function () { if (target) target.scrollIntoView({ behavior: reduce ? "auto" : "smooth" }); }, reduce ? 0 : 450);
    });
  });

  /* ---------- download a 1080x1350 PNG (LinkedIn) ---------- */
  var dl = document.getElementById("poster-download");
  if (dl) dl.addEventListener("click", function () {
    var cv = document.createElement("canvas");
    cv.width = 1080; cv.height = 1350;
    var cs = getComputedStyle(hero), c = function (n) { return cs.getPropertyValue(n).trim(); };
    drawPoster(cv.getContext("2d"), currentName(), {
      wall: c("--poster-wall"), paper: c("--poster-paper"), ink: c("--poster-ink"), muted: c("--poster-muted"),
      stamp: c("--poster-stamp"), perf: c("--poster-perforation"), label: c("--poster-wall-muted")
    });
    var a = document.createElement("a");
    a.download = "missing-" + (currentName().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "your-business") + ".png";
    a.href = cv.toDataURL("image/png");
    document.body.appendChild(a); a.click(); a.remove();
  });

  function drawPoster(ctx, name, C) {
    var W = 1080, H = 1350, pw = 860, ph = 1200;
    var fit = function (text, font, max, size, stretch) {
      do { ctx.font = font.replace("#", size); ctx.fontStretch = stretch || "normal"; size -= 2; }
      while (ctx.measureText(text).width > max && size > 20);
    };
    ctx.fillStyle = C.wall; ctx.fillRect(0, 0, W, H);
    ctx.save(); ctx.translate(W / 2, H / 2); ctx.rotate(-1.5 * Math.PI / 180); ctx.translate(-pw / 2, -ph / 2);
    ctx.shadowColor = "rgba(0,0,0,.5)"; ctx.shadowBlur = 40; ctx.shadowOffsetY = 18;
    ctx.fillStyle = C.paper; ctx.fillRect(0, 0, pw, ph); ctx.shadowColor = "transparent";
    ctx.fillStyle = C.ink; ctx.strokeStyle = C.ink; ctx.textAlign = "center";
    fit("MISSING", "900 #px Archivo", pw - 80, 300, "condensed"); ctx.fillText("MISSING", pw / 2, 230);
    ctx.setLineDash([14, 10]); ctx.lineWidth = 3; ctx.strokeRect(100, 280, pw - 200, 340); ctx.setLineDash([]);
    ctx.lineWidth = 4; ctx.lineJoin = "round"; ctx.beginPath();
    var ox = pw / 2 - 160, oy = 330, i;
    ctx.moveTo(ox + 20, oy + 230); ctx.lineTo(ox + 20, oy + 90); ctx.lineTo(ox + 300, oy + 90); ctx.lineTo(ox + 300, oy + 230);
    ctx.moveTo(ox, oy + 90); ctx.lineTo(ox + 25, oy + 35); ctx.lineTo(ox + 295, oy + 35); ctx.lineTo(ox + 320, oy + 90); ctx.closePath();
    for (i = 0; i < 6; i++) { ctx.moveTo(ox + 25 + i * 50, oy + 35); ctx.lineTo(ox + 50 + i * 50, oy + 90); }
    ctx.moveTo(ox + 60, oy + 230); ctx.lineTo(ox + 60, oy + 130); ctx.lineTo(ox + 125, oy + 130); ctx.lineTo(ox + 125, oy + 230);
    ctx.rect(ox + 170, oy + 130, 95, 60); ctx.moveTo(ox - 25, oy + 230); ctx.lineTo(ox + 345, oy + 230); ctx.stroke();
    ctx.font = "900 50px Archivo"; ctx.fillText("?", ox + 217, oy + 178);
    ctx.fillStyle = C.muted; ctx.font = "22px 'Special Elite'"; ctx.fillText("NO PHOTO ON FILE", pw / 2, 660);
    ctx.fillStyle = C.ink; fit(name, "#px 'Special Elite'", pw - 120, 70); ctx.fillText(name, pw / 2, 750);
    ctx.textAlign = "left";
    ["LAST SEEN: page 1 of Google", "NOT SEEN: in any AI answer", "IF FOUND: run a free AI check"].forEach(function (l, k) {
      fit(l, "#px 'Special Elite'", pw - 180, 32); ctx.fillText(l, 90, 830 + k * 50);
    });
    ctx.save(); ctx.translate(pw / 2, 450); ctx.rotate(-7 * Math.PI / 180);
    ctx.globalCompositeOperation = "multiply"; ctx.strokeStyle = C.stamp; ctx.fillStyle = C.stamp;
    ctx.lineWidth = 7; ctx.strokeRect(-330, -62, 660, 124); ctx.lineWidth = 3; ctx.strokeRect(-320, -52, 640, 104);
    ctx.textAlign = "center"; fit("NOT IN THE AI ANSWER", "800 #px Archivo", 600, 72, "condensed"); ctx.fillText("NOT IN THE AI ANSWER", 0, 12);
    ctx.fontStretch = "normal"; ctx.font = "600 22px Inter"; ctx.fillText("C H E C K E D   B Y   C U S T O M E R S ,   D A I L Y", 0, 46);
    ctx.restore();
    ctx.strokeStyle = C.perf; ctx.setLineDash([8, 6]); ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(0, ph - 200); ctx.lineTo(pw, ph - 200); ctx.stroke();
    var n = 8, tw = pw / n;
    for (i = 1; i < n; i++) { ctx.beginPath(); ctx.moveTo(i * tw, ph - 200); ctx.lineTo(i * tw, ph); ctx.stroke(); }
    ctx.setLineDash([]); ctx.fillStyle = C.ink; ctx.font = "22px 'Special Elite'"; ctx.textAlign = "center";
    for (i = 0; i < n; i++) { ctx.save(); ctx.translate(i * tw + tw / 2 + 8, ph - 100); ctx.rotate(-Math.PI / 2); ctx.fillText("Free AI check", 0, 0); ctx.restore(); }
    ctx.restore();
    ctx.fillStyle = C.label; ctx.font = "500 20px Inter"; ctx.textAlign = "right"; ctx.fillText("Illustration", W - 30, H - 24);
  }
})();
