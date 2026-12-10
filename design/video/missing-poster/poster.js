// Missing poster hero loop. Deterministic: every pixel is a function of t (window.seek).
(() => {
  const D = 10;                       // loop length, seconds
  const $ = (id) => document.getElementById(id);
  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const lerp = (a, b, p) => a + (b - a) * p;
  const prog = (t, a, b) => clamp((t - a) / (b - a));
  const io = (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2);
  const out = (p) => 1 - Math.pow(1 - p, 3);
  const inn = (p) => p * p * p;
  // closed-form spring step response (0 -> 1), damping ratio z >= 0.72
  const spring = (dt, f = 2.2, z = 0.74) => {
    if (dt <= 0) return 0;
    const w = 2 * Math.PI * f, wd = w * Math.sqrt(1 - z * z);
    return 1 - Math.exp(-z * w * dt) * (Math.cos(wd * dt) + (z * w / wd) * Math.sin(wd * dt));
  };
  // seeded PRNG (mulberry32)
  const rng = ((s) => () => { s |= 0; s = (s + 0x6d2b79f5) | 0; let r = Math.imul(s ^ (s >>> 15), 1 | s);
    r = (r + Math.imul(r ^ (r >>> 7), 61 | r)) ^ r; return ((r ^ (r >>> 14)) >>> 0) / 4294967296; })(20261210);

  // personalisation: ?name=Acme+Dental (text only, never HTML)
  const raw = new URLSearchParams(location.search).get("name") || "Your Business";
  const NAME = raw.replace(/[^\p{L}\p{N} &'.\-]/gu, "").trim().slice(0, 28).toUpperCase() || "YOUR BUSINESS";
  const nameEl = $("name");
  nameEl.style.fontSize = (NAME.length > 18 ? Math.max(30, 50 * 18 / NAME.length) : 50) + "px";

  const LINES = [
    ["l1-t", "LAST SEEN: page 1 of Google", 3.55],
    ["l2-t", "NOT SEEN: in any AI answer", 4.25],
    ["l3-t", "IF FOUND: run a free AI check", 4.95],
  ];
  const CPS = 46;                      // typewriter characters per second

  // tear-off tabs
  const N_TABS = 8, TAB_W = 75, TORN = 3;
  const tabs = [];
  for (let i = 0; i < N_TABS; i++) {
    const el = document.createElement("div");
    el.className = "tab"; el.style.left = i * TAB_W + "px";
    const b = document.createElement("b"); b.textContent = "Free AI check"; el.appendChild(b);
    $("tabs").appendChild(el);
    tabs.push({ el, ph: rng() * Math.PI * 2, amp: 0.6 + rng() * 0.8 });
  }
  const fly = $("fly");
  $("poster").appendChild(fly);       // fly lives in poster space
  fly.style.left = TORN * TAB_W + "px"; fly.style.top = 860 - 150 + "px";

  const staples = [[46, 22, -4], [520, 24, 3], [46, 694, 2], [520, 692, -3]].map(([x, y, r], i) => {
    const el = $("st" + i); el.style.left = x + "px"; el.style.top = y + "px"; return { el, r, at: 0.98 + i * 0.07 };
  });
  const shopPaths = ["s5", "s1", "s2", "s3", "s4"].map($);

  const type = (el, text, t, t0) => {
    const n = clamp(Math.floor((t - t0) * CPS), 0, text.length);
    el.textContent = text.slice(0, n);
    return n;
  };

  window.seek = async (T) => {
    const t = ((T % D) + D) % D;

    // camera: periodic drift (exact loop) + stamp punch
    const ph = (2 * Math.PI * t) / D;
    const punch = t > 5.75 ? 0.018 * Math.exp(-(t - 5.75) * 5) : 0;
    $("cam").style.transform =
      `translate(${Math.sin(ph) * 8}px, ${Math.cos(ph) * 5 - 5}px) scale(${1.015 + 0.008 * Math.sin(ph) + punch})`;

    // poster: slap on, settle, then fall off the wall
    const s = spring(t - 0.6, 2.4, 0.76);
    let px = lerp(-60, 0, s), py = lerp(-50, 0, s), rot = lerp(-9, -2, s), sc = lerp(1.14, 1, s);
    let op = clamp((t - 0.6) / 0.12);
    // bottom staples give at 8.55, poster swings; top staples give at 9.0, poster drops
    const swing = spring(t - 8.55, 1.6, 0.72);
    rot += 3.5 * swing;
    const drop = prog(t, 9.0, 9.75);
    py += 1350 * inn(drop); px += 120 * inn(drop); rot += 16 * inn(drop);
    if (t < 0.6) op = 0;
    const poster = $("poster");
    poster.style.opacity = op;
    poster.style.transform = `translate(${px}px, ${py}px) rotate(${rot}deg) scale(${sc})`;
    $("shadow").style.transform = `translate(${6 * (1 - s) + 18 * drop}px, ${10 * (1 - s) + 30 * drop}px)`;
    $("shadow").style.opacity = lerp(0.5, 1, s) * (1 - drop * 0.6);

    staples.forEach((st, i) => {
      const k = spring(t - st.at, 4, 0.75);
      const gone = i >= 2 ? prog(t, 8.55, 8.85) : prog(t, 9.0, 9.25);
      st.el.style.opacity = (t > st.at ? 1 : 0) * (1 - gone);
      st.el.style.transform = `translateY(${-40 * gone}px) rotate(${st.r + 40 * gone}deg) scale(${lerp(1.8, 1, k)})`;
    });

    // MISSING: masked rise
    const m = spring(t - 1.1, 2.0, 0.8);
    $("missing-in").style.transform = `translateY(${(1 - m) * 105}%)`;
    $("missing-in").style.display = "block";

    // photo placeholder: dashed frame + shopfront line drawing + "?"
    $("frame").style.strokeDashoffset = 1000 * (1 - io(prog(t, 1.45, 2.1)));
    shopPaths.forEach((p, i) => {
      p.style.strokeDasharray = "100 100";
      p.style.strokeDashoffset = 100 * (1 - out(prog(t, 1.6 + i * 0.14, 2.05 + i * 0.14)));
    });
    const q = spring(t - 2.45, 3, 0.74);
    $("q").style.opacity = t > 2.45 ? 1 : 0;
    $("q").setAttribute("transform", `translate(275 162) scale(${q}) translate(-275 -162)`);
    type($("cap-t"), "NO PHOTO ON FILE", t, 2.5);

    // name types in with a caret
    const n = type($("name-t"), NAME, t, 2.8);
    const typing = t > 2.75 && t < 3.75;
    $("caret").style.opacity = typing && (n < NAME.length || Math.floor(t * 4) % 2 === 0) ? 1 : 0;

    LINES.forEach(([id, text, t0]) => type($(id), text, t, t0));

    // stamp slam
    const st = spring(t - 5.7, 3.2, 0.74);
    const stamp = $("stamp");
    stamp.style.opacity = t > 5.7 ? clamp((t - 5.7) / 0.06) : 0;
    stamp.style.transform = `rotate(${lerp(-14, -7, st)}deg) scale(${lerp(1.7, 1, st)})`;

    // tabs flutter (one moves at a time: a gust passes left to right), one tears off
    const gust = prog(t, 6.4, 7.5);
    tabs.forEach((tb, i) => {
      const local = clamp(gust * 1.6 - i * 0.08);
      const env = Math.sin(Math.PI * local);
      const a = env * tb.amp * 7 * Math.sin(t * 13 + tb.ph);
      tb.el.style.transform = `rotate(${a}deg)`;
      tb.el.style.visibility = i === TORN && t >= 7.35 ? "hidden" : "inherit";
    });
    // the torn tab: pulled down then flutters off
    const tear = prog(t, 7.35, 8.5);
    const pull = spring(t - 7.1, 2.8, 0.75);
    fly.style.opacity = t >= 7.35 && t < 8.5 ? 1 - prog(t, 8.3, 8.5) : 0;
    fly.style.transform =
      `translate(${220 * out(tear)}px, ${18 * pull + 520 * inn(tear)}px) rotate(${-4 + 38 * io(tear) + 8 * Math.sin(tear * 9)}deg)`;

    $("hud").textContent = t.toFixed(2) + "s / " + D + "s   space play · ←/→ frame · R replay";
  };

  // preview controls (the only clock; the renderer never uses it)
  let playing = false, t0 = 0, cur = 0;
  const loop = (now) => { if (!playing) return; cur = ((now - t0) / 1000) % D; window.seek(cur); requestAnimationFrame(loop); };
  addEventListener("keydown", (e) => {
    if (e.code === "Space") { playing = !playing; if (playing) { t0 = performance.now() - cur * 1000; requestAnimationFrame(loop); } }
    if (e.code === "ArrowRight") { playing = false; cur = (cur + 1 / 30) % D; window.seek(cur); }
    if (e.code === "ArrowLeft") { playing = false; cur = (cur - 1 / 30 + D) % D; window.seek(cur); }
    if (e.code === "KeyR") { cur = 0; t0 = performance.now(); if (!playing) { playing = true; requestAnimationFrame(loop); } }
  });

  if (new URLSearchParams(location.search).has("render")) document.body.classList.add("render");
  window.DURATION = D;
  document.fonts.ready.then(() => { window.seek(0); window.ready = true; });
})();
