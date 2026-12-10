/* Shared 3D layer for the landing page: one fixed Three.js canvas behind/over every section.
   Each scroll hand-off moves an object from one section's anchor to the next:
     hero chat → source network → "you" node → health-score ring → 4 pillar arcs
     → one point that travels the 3-step line → draws the report chart → becomes the final caret.
   Positions are computed in screen pixels from DOM anchors ([data-anchor]) so 3D and HTML stay aligned.
   Progress values come from landing.js (window.ASO_SCROLL). Falls back to a static page (html.no3d). */
import * as THREE from "./vendor/three.module.min.js";

const root = document.documentElement;
const canvas = document.getElementById("scene");
const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function fallback() {
  root.classList.add("no3d");
  if (canvas) canvas.remove();
}

if (reduce || !canvas || root.classList.contains("no-motion")) fallback();
else {
  try { start(); } catch (err) { fallback(); }
}

function start() {
  const mobile = window.matchMedia("(max-width: 900px)").matches;
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, mobile ? 1.5 : 2));
  renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  const scene = new THREE.Scene();
  const CAM_Z = 12;
  const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 60);
  camera.position.set(0, 0, CAM_Z);

  // ---------- helpers
  const P = () => window.ASO_SCROLL || {};
  const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const remap = (v, a, b) => clamp((v - a) / (b - a));
  const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const mix = (a, b, t) => a + (b - a) * t;
  let W = 1, H = 1, k = 1; // k = world units per CSS pixel on the z=0 plane
  const toWorld = (x, y, out) => out.set((x - W / 2) * k, -(y - H / 2) * k, 0);
  const pt = (x = 0, y = 0) => ({ x, y });
  const lerpPt = (a, b, t, out = pt()) => { out.x = mix(a.x, b.x, t); out.y = mix(a.y, b.y, t); return out; };
  const $ = (s) => document.querySelector(s);
  const rectOf = (el) => (el ? el.getBoundingClientRect() : null);
  const centerOf = (el, out = pt()) => { const r = rectOf(el); if (r) { out.x = r.left + r.width / 2; out.y = r.top + r.height / 2; } return out; };

  function resize() {
    W = window.innerWidth; H = window.innerHeight;
    renderer.setSize(W, H, false);
    camera.aspect = W / H; camera.updateProjectionMatrix();
    k = (2 * CAM_Z * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2))) / H;
  }
  resize();
  window.addEventListener("resize", resize);

  // ---------- palette (from tokens; hard values only here because WebGL can't read CSS variables cheaply)
  const css = getComputedStyle(document.querySelector('[data-theme="night"]') || root);
  const tok = (name, fb) => new THREE.Color((css.getPropertyValue(name) || fb).trim() || fb);
  const GOLD_NIGHT = tok("--color-accent", "#D4B47A");
  const GOLD_DAY = new THREE.Color(getComputedStyle(root).getPropertyValue("--color-accent").trim() || "#8C6A2F");
  const CREAM = tok("--color-ink", "#F3EFE6");
  const MUTED = tok("--color-muted", "#A7ACB8");
  const DIM = tok("--color-line", "#252C3B");

  // ---------- lights
  scene.add(new THREE.AmbientLight(0xffffff, 0.9));
  const key = new THREE.DirectionalLight(0xffffff, 2.2); key.position.set(4, 6, 8); scene.add(key);
  const rim = new THREE.PointLight(GOLD_NIGHT, 30, 30); rim.position.set(-5, -3, 6); scene.add(rim);

  // soft round sprite for particles and halos
  const glowTex = (() => {
    const c = document.createElement("canvas"); c.width = c.height = 64;
    const g = c.getContext("2d"), grd = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    grd.addColorStop(0, "rgba(255,255,255,1)"); grd.addColorStop(0.35, "rgba(255,255,255,0.45)"); grd.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = grd; g.fillRect(0, 0, 64, 64);
    const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
  })();

  // ---------- particles: a quiet field of points, only on night sections
  const COUNT = mobile ? 260 : 700;
  const pGeo = new THREE.BufferGeometry();
  const pos = new Float32Array(COUNT * 3);
  for (let i = 0; i < COUNT; i++) {
    pos[i * 3] = (Math.random() - 0.5) * 26;
    pos[i * 3 + 1] = (Math.random() - 0.5) * 18;
    pos[i * 3 + 2] = -Math.random() * 14 + 1;
  }
  pGeo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const pMat = new THREE.PointsMaterial({ size: 0.09, map: glowTex, color: CREAM, transparent: true, opacity: 0.5,
    depthWrite: false, blending: THREE.AdditiveBlending, sizeAttenuation: true });
  const field = new THREE.Points(pGeo, pMat);
  const fieldGroup = new THREE.Group(); fieldGroup.add(field); scene.add(fieldGroup);

  // ---------- nodes
  const sphere = new THREE.SphereGeometry(1, 32, 20);
  const mkNode = (color, emissive) => new THREE.Mesh(sphere, new THREE.MeshStandardMaterial({
    color, emissive, emissiveIntensity: 0.35, roughness: 0.35, metalness: 0.25, transparent: true }));
  const mkHalo = (color) => new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, color, transparent: true,
    blending: THREE.AdditiveBlending, depthWrite: false }));

  const SOURCES = 6;
  const sources = [];
  for (let i = 0; i < SOURCES; i++) { const m = mkNode(MUTED, MUTED); scene.add(m); sources.push(m); }
  const hub = mkNode(GOLD_NIGHT, GOLD_NIGHT); scene.add(hub);
  const hubHalo = mkHalo(GOLD_NIGHT); scene.add(hubHalo);
  const you = mkNode(DIM, DIM); scene.add(you);
  const youHalo = mkHalo(GOLD_NIGHT); scene.add(youHalo);

  // lines hub → sources, and "connected" rays around the you node at the end of the steps
  const lineGeo = new THREE.BufferGeometry();
  lineGeo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(SOURCES * 2 * 3), 3));
  const lineMat = new THREE.LineBasicMaterial({ color: GOLD_NIGHT, transparent: true, opacity: 0 });
  const lines = new THREE.LineSegments(lineGeo, lineMat); lines.frustumCulled = false; scene.add(lines);
  const RAYS = 6;
  const rayGeo = new THREE.BufferGeometry();
  rayGeo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(RAYS * 2 * 3), 3));
  const rayMat = new THREE.LineBasicMaterial({ color: GOLD_DAY, transparent: true, opacity: 0 });
  const rays = new THREE.LineSegments(rayGeo, rayMat); rays.frustumCulled = false; scene.add(rays);

  // ---------- health-score ring: 4 arc segments (base + fill), each later becomes a pillar icon
  const VALUES = [0.30, 0.55, 0.45, 0.20]; // example only: Cited, Correct, Crawlable, Converting (avg ≈ 38)
  const GAP = 0.16, SPAN = Math.PI / 2 - GAP, TUB = 64, RAD = 10;
  class Arc extends THREE.Curve {
    constructor(a0) { super(); this.a0 = a0; }
    getPoint(t, out = new THREE.Vector3()) { const a = this.a0 - t * SPAN; return out.set(Math.cos(a), Math.sin(a), 0); }
  }
  const segs = [];
  for (let i = 0; i < 4; i++) {
    const curve = new Arc(Math.PI / 2 - i * (Math.PI / 2) - GAP / 2);
    const base = new THREE.Mesh(new THREE.TubeGeometry(curve, TUB, 0.022, RAD, false),
      new THREE.MeshStandardMaterial({ color: DIM, emissive: DIM, emissiveIntensity: 0.4, transparent: true, roughness: 0.6 }));
    const fill = new THREE.Mesh(new THREE.TubeGeometry(curve, TUB, 0.05, RAD, false),
      new THREE.MeshStandardMaterial({ color: GOLD_NIGHT, emissive: GOLD_NIGHT, emissiveIntensity: 0.35, roughness: 0.3, metalness: 0.4, transparent: true }));
    const icon = new THREE.Mesh(new THREE.TubeGeometry(curve, TUB, 0.12, RAD, false),
      new THREE.MeshStandardMaterial({ color: GOLD_DAY, emissive: GOLD_DAY, emissiveIntensity: 0.2, roughness: 0.4, transparent: true }));
    const g = new THREE.Group(); g.add(base, fill, icon); scene.add(g);
    segs.push({ g, base, fill, icon });
  }
  const perSeg = RAD * 6;

  // ---------- network layout (fractions of the .net-anchor box, from its centre)
  const ANG = [-150, -95, -35, 25, 95, 150].map((d) => THREE.MathUtils.degToRad(d));
  const YOU_OFF = { x: 0.30, y: 0.40 };

  // ---------- pointer parallax for depth
  const mouse = { x: 0, y: 0, sx: 0, sy: 0 };
  window.addEventListener("pointermove", (e) => { mouse.x = e.clientX / W - 0.5; mouse.y = e.clientY / H - 0.5; }, { passive: true });

  // ---------- DOM refs
  const el = {
    chat: $("#hero-chat"), ghost: $("[data-ghost]"), net: $('[data-anchor="net"]'), ring: $('[data-anchor="ring"]'),
    pillars: [0, 1, 2, 3].map((i) => $(`[data-anchor="pillar-${i}"] .pillar-mark`)),
    steps: [0, 1, 2].map((i) => $(`[data-anchor="step-${i}"]`)),
    chart: $(".chart"), chartLine: $(".chart-line"), caret: $('[data-anchor="caret"]'),
    labels: Array.from(document.querySelectorAll(".node-labels [data-label]")),
    night: Array.from(document.querySelectorAll('main [data-theme="night"]')),
  };
  const chartPts = (el.chartLine ? el.chartLine.getAttribute("points") : "0,0 400,0").trim().split(/\s+/).map((s) => s.split(",").map(Number));
  const chartLen = (() => { let L = 0; for (let i = 1; i < chartPts.length; i++) L += Math.hypot(chartPts[i][0] - chartPts[i - 1][0], chartPts[i][1] - chartPts[i - 1][1]); return L; })();
  function chartPoint(u, out) { // u in 0..1 along the polyline, in screen px (viewBox 400×140, preserveAspectRatio none)
    const r = rectOf(el.chart); if (!r) return out;
    let d = u * chartLen, i = 1;
    for (; i < chartPts.length; i++) {
      const seg = Math.hypot(chartPts[i][0] - chartPts[i - 1][0], chartPts[i][1] - chartPts[i - 1][1]);
      if (d <= seg || i === chartPts.length - 1) { const t = seg ? clamp(d / seg) : 0;
        out.x = r.left + (mix(chartPts[i - 1][0], chartPts[i][0], t) / 400) * r.width;
        out.y = r.top + (mix(chartPts[i - 1][1], chartPts[i][1], t) / 140) * r.height; return out; }
      d -= seg;
    }
    return out;
  }
  const stepDot = (i, out = pt()) => { const r = rectOf(el.steps[i]); if (r) { out.x = r.left + 9; out.y = r.top + 19; } return out; };

  // reusable scratch objects (no allocations in the loop)
  const v = new THREE.Vector3(), v2 = new THREE.Vector3(), col = new THREE.Color();
  const A = pt(), B = pt(), C = pt(), D = pt(), E = pt(), Y = pt(), S = pt(), hubP = pt(), chatC = pt(), netC = pt(), ringC = pt();
  const srcP = Array.from({ length: SOURCES }, () => pt());
  const segP = Array.from({ length: 4 }, () => pt());
  const tmp = pt();

  function place(mesh, p, rPx, alpha) {
    mesh.visible = alpha > 0.01 && rPx > 0.2;
    if (!mesh.visible) return;
    toWorld(p.x, p.y, mesh.position);
    mesh.scale.setScalar(rPx * k);
    mesh.material.opacity = alpha;
  }
  function label(name, p, alpha) {
    const span = el.labels.find((s) => s.dataset.label === name);
    if (!span) return;
    span.style.opacity = alpha.toFixed(3);
    if (alpha > 0.01) span.style.transform = `translate(${p.x.toFixed(1)}px, ${(p.y + 12).toFixed(1)}px) translate(-50%, 0)`;
  }

  const t0 = performance.now();
  function frame() {
    const t = (performance.now() - t0) / 1000;
    const p = P();
    const hero = p.hero || 0, why = p.why || 0, toScore = p.toScore || 0, toPillars = p.toPillars || 0,
          toHow = p.toHow || 0, steps = p.steps || 0, toReport = p.toReport || 0, toFinal = p.toFinal || 0;

    // how much of the viewport is a night band (particles and halos fade on light sections)
    let nightPx = 0;
    for (const s of el.night) { const r = s.getBoundingClientRect(); nightPx += Math.max(0, Math.min(r.bottom, H) - Math.max(r.top, 0)); }
    const night = clamp(nightPx / H);
    col.copy(GOLD_DAY).lerp(GOLD_NIGHT, night);

    // particles drift and parallax
    mouse.sx += (mouse.x - mouse.sx) * 0.05; mouse.sy += (mouse.y - mouse.sy) * 0.05;
    fieldGroup.rotation.y = t * 0.01 + mouse.sx * 0.25;
    fieldGroup.rotation.x = mouse.sy * 0.15;
    fieldGroup.position.y = (window.scrollY * k * 0.12) % 9;
    pMat.opacity = 0.55 * night;
    field.visible = night > 0.02;

    // ---- 1 → 2: the answer card breaks into the sources AI trusts
    centerOf(el.chat, chatC);
    const nr = rectOf(el.net);
    if (nr) { netC.x = nr.left + nr.width / 2; netC.y = nr.top + nr.height / 2; }
    const spawn = ease(remap(hero, 0.3, 0.95));
    const leave = ease(remap(toScore, 0.1, 0.55));
    const netScale = nr ? Math.min(nr.width, nr.height * 1.1) : 300;
    for (let i = 0; i < SOURCES; i++) {
      const a = ANG[i] + Math.sin(t * 0.25 + i) * 0.04 + why * 0.25;
      B.x = netC.x + Math.cos(a) * netScale * 0.40; B.y = netC.y + Math.sin(a) * netScale * 0.36;
      const st = ease(remap(spawn, i * 0.06, 0.7 + i * 0.05));
      lerpPt(chatC, B, st, srcP[i]);
      const alpha = st * (1 - leave);
      place(sources[i], srcP[i], mix(3, 7, st), alpha);
      label(String(i), srcP[i], alpha * ease(remap(why, 0.05, 0.35)));
    }
    lerpPt(chatC, netC, spawn, hubP);
    const hubAlpha = spawn * (1 - leave);
    place(hub, hubP, 12, hubAlpha);
    hub.material.color.copy(col); hub.material.emissive.copy(col);
    hubHalo.visible = hub.visible && night > 0.05;
    if (hubHalo.visible) { toWorld(hubP.x, hubP.y, hubHalo.position); hubHalo.scale.setScalar(90 * k); hubHalo.material.opacity = 0.5 * hubAlpha * night; }
    label("hub", hubP, hubAlpha * ease(remap(why, 0.05, 0.35)));

    // lines grow from the answer to each source
    const grow = ease(remap(why, 0.0, 0.4)) * (1 - leave);
    const lp = lineGeo.attributes.position.array;
    toWorld(hubP.x, hubP.y, v);
    for (let i = 0; i < SOURCES; i++) {
      lerpPt(hubP, srcP[i], grow, tmp); toWorld(tmp.x, tmp.y, v2);
      lp.set([v.x, v.y, -0.01, v2.x, v2.y, -0.01], i * 6);
    }
    lineGeo.attributes.position.needsUpdate = true;
    lineMat.opacity = 0.55 * grow * spawn; lineMat.color.copy(col);
    lines.visible = lineMat.opacity > 0.01;

    // ---- the "you" node: ghost card → dim network node → ring core → (hidden in pillars) → steps → chart → caret
    centerOf(el.ghost, A);
    B.x = netC.x + YOU_OFF.x * netScale; B.y = netC.y + YOU_OFF.y * netScale;
    centerOf(el.ring, ringC);
    let yR = 9, yA = 0, bright = 0, rayA = 0;
    if (toFinal > 0) {
      chartPoint(1, D); centerOf(el.caret, E);
      lerpPt(D, E, ease(remap(toFinal, 0, 0.8)), Y);
      yA = 1 - ease(remap(toFinal, 0.8, 1)); yR = mix(9, 3, ease(remap(toFinal, 0.5, 1))); bright = 1;
    } else if (toReport > 0) {
      stepDot(2, D); chartPoint(0, E);
      if (toReport < 0.35) lerpPt(D, E, ease(remap(toReport, 0, 0.35)), Y); else chartPoint(remap(toReport, 0.35, 1), Y);
      yA = 1; bright = 1; rayA = 1 - remap(toReport, 0, 0.2);
    } else if (toHow > 0.55) {
      const s = steps * 2, i = Math.min(1, Math.floor(s));
      stepDot(i, D); stepDot(i + 1, E); lerpPt(D, E, ease(clamp(s - i)), Y);
      yA = ease(remap(toHow, 0.55, 1)); bright = mix(0.4, 1, steps);
      rayA = ease(remap(steps, 0.8, 1));
    } else {
      lerpPt(A, B, ease(remap(hero, 0.3, 0.95)), Y);
      lerpPt(Y, ringC, ease(remap(toScore, 0.15, 0.75)), Y);
      yA = ease(remap(hero, 0.25, 0.6)) * (1 - ease(remap(toScore, 0.55, 0.85)));
      bright = ease(remap(toScore, 0.2, 0.6));
      yR = mix(8, 16, bright) * (1 + ease(remap(toScore, 0.55, 0.85)) * 2);
      yR *= 1 + Math.sin(t * 6) * 0.04 * (1 - bright); // the dim node flickers
    }
    place(you, Y, yR, yA);
    you.material.color.copy(DIM).lerp(col, bright); you.material.emissive.copy(you.material.color);
    youHalo.visible = you.visible && bright > 0.05;
    if (youHalo.visible) { toWorld(Y.x, Y.y, youHalo.position); youHalo.scale.setScalar(mix(40, 110, night) * k); youHalo.material.opacity = 0.65 * bright * yA * mix(0.25, 1, night); }
    label("you", Y, yA * ease(remap(why, 0.1, 0.4)) * (1 - ease(remap(toScore, 0.05, 0.25))));

    // connected rays at the end of the steps: the point now has sources pointing at it
    const rpos = rayGeo.attributes.position.array;
    for (let i = 0; i < RAYS; i++) {
      const a = (i / RAYS) * Math.PI * 2 + t * 0.3;
      S.x = Y.x + Math.cos(a) * 16; S.y = Y.y + Math.sin(a) * 16; toWorld(S.x, S.y, v);
      S.x = Y.x + Math.cos(a) * 30; S.y = Y.y + Math.sin(a) * 30; toWorld(S.x, S.y, v2);
      rpos.set([v.x, v.y, 0, v2.x, v2.y, 0], i * 6);
    }
    rayGeo.attributes.position.needsUpdate = true;
    rayMat.opacity = 0.8 * rayA * yA; rayMat.color.copy(col);
    rays.visible = rayMat.opacity > 0.01;

    // ---- ring → pillar icons → one point on the line
    const rr = rectOf(el.ring);
    const R = rr ? rr.width * 0.37 : 150;
    const appear = ease(remap(toScore, 0.2, 0.65));
    for (let i = 0; i < 4; i++) {
      const sg = segs[i];
      const tp = ease(remap(toPillars, 0.15 + i * 0.05, 0.7 + i * 0.05));
      const tc = ease(remap(toHow, 0.15 + i * 0.05, 0.6 + i * 0.05));
      centerOf(el.pillars[i], C);
      let rad, alpha, fillFrac;
      if (tc > 0) { stepDot(0, D); lerpPt(C, D, tc, segP[i]); rad = mix(20, 0, tc); alpha = 1 - tc * 0.5; fillFrac = VALUES[i]; }
      else { lerpPt(ringC, C, tp, segP[i]); rad = mix(R, 20, tp); alpha = appear; fillFrac = mix(ease(remap(toScore, 0.4, 1)) * VALUES[i], 1, tp); }
      const vis = alpha > 0.01 && rad > 0.5;
      sg.g.visible = vis;
      if (!vis) continue;
      toWorld(segP[i].x, segP[i].y, sg.g.position);
      sg.g.scale.setScalar(rad * k * mix(0.6, 1, appear));
      const tilt = (1 - tp) * (1 - tc);
      sg.g.rotation.set(0.28 * tilt + mouse.sy * 0.3 * tilt, Math.sin(t * 0.6) * 0.18 * tilt + mouse.sx * 0.4 * tilt, tp * Math.PI * (i % 2 ? -0.5 : 0.5) * (1 - tc) + tc * Math.PI);
      const iconMix = Math.max(ease(remap(tp, 0.5, 1)), tc > 0 ? 1 : 0);
      sg.base.material.opacity = alpha * (1 - iconMix);
      sg.fill.material.opacity = alpha * (1 - iconMix);
      sg.icon.visible = iconMix > 0.01;
      sg.icon.material.opacity = alpha * iconMix;
      sg.icon.material.color.copy(col); sg.icon.material.emissive.copy(col);
      sg.fill.material.color.copy(col); sg.fill.material.emissive.copy(col);
      sg.fill.geometry.setDrawRange(0, Math.round(fillFrac * TUB) * perSeg);
    }

    rim.intensity = 30 * night;
    renderer.render(scene, camera);
  }

  // hide everything until the first frame has real layout, then run
  renderer.setAnimationLoop(frame);
  root.classList.add("has3d");
}
