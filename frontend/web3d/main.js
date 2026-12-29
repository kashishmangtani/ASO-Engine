/*
 * TopNotchListing 3D layer (preview): "your business climbs the search results, then AI recommends it".
 * Layered separation (web3d-integration-patterns, Pattern 1):
 *   3D layer        Three.js: a tilted stack of search-result cards, a search bar, rank numbers, an AI answer card
 *   Animation layer GSAP: one looping timeline owns card positions/opacity and a plain `state` object;
 *                   ScrollTrigger scrubs `state.scroll`. The render loop only reads state (one owner per property).
 *   UI layer        the existing HTML on top; nothing here is needed to read or use the page.
 * Built with esbuild into ../redesign/web3d.js (same-origin, no inline script, CSP-safe).
 * Reduced motion: the finished frame (you at #1, AI recommending you), no loop, no scroll scrub, no tilt.
 * No WebGL: nothing runs and the CSS fallback stays.
 * Business names and domains are made up (.example) for illustration.
 */
import {
  AdditiveBlending, BufferAttribute, BufferGeometry, CanvasTexture, CatmullRomCurve3, Group, Mesh,
  MeshBasicMaterial, NormalBlending, PerspectiveCamera, PlaneGeometry, Points, PointsMaterial, Scene,
  SRGBColorSpace, TubeGeometry, Vector3, WebGLRenderer,
} from "three";
import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

gsap.registerPlugin(ScrollTrigger);
gsap.ticker.lagSmoothing(0);

const REDUCE = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const FINE = window.matchMedia("(pointer: fine)").matches;
const SMALL = window.matchMedia("(max-width: 760px)").matches;

const SANS = '"Manrope", system-ui, "Segoe UI", sans-serif';
const SERIF = '"Playfair Display", Georgia, serif';
const PX = 240; // canvas pixels per world unit
const CARD_W = 4.2, CARD_H = 0.66, GAP = 0.14, BAR_H = 0.6;
const BUBBLE_W = 3.1, BUBBLE_H = 1.3;

/* ------------------------------------------------------------------ Content per page */
const SCENES = {
  home: {
    query: "dentist open on sunday near me",
    you: ["Your Clinic", "yourclinic.example", 4.9, "Open Sun 10–2"],
    others: [
      ["City Smile Dental", "citysmile.example", 4.6, "Open Sun 9–1"],
      ["BrightCare Dentists", "brightcare.example", 4.4, "Open Sun 10–4"],
      ["Lakeside Dental Studio", "lakeside.example", 4.3, "Open Sun 10–2"],
      ["Parkview Family Dental", "parkview.example", 4.1, "Open Sat–Sun"],
    ],
    ai: ["For a Sunday visit, I'd recommend", [["Your Clinic", true], [": open 10–2,", false]], "with great reviews for implants."],
  },
  how: {
    query: "family lawyer near me",
    you: ["Your Law Firm", "yourfirm.example", 4.9, "Free first call"],
    others: [["Hale & Co Solicitors", "haleco.example", 4.5, "Open today"], ["Northgate Legal", "northgate.example", 4.3, "Open today"], ["Bright Family Law", "brightfamily.example", 4.2, "Closes 6pm"]],
    ai: ["For a family matter, I'd suggest", [["Your Law Firm", true], [": free first call,", false]], "and specialists in custody cases."],
  },
  services: {
    query: "plumber open now near me",
    you: ["Your Plumbing Co", "yourplumbing.example", 4.8, "Open 24 hours"],
    others: [["FlowRight Plumbing", "flowright.example", 4.5, "Open now"], ["City Pipe Pros", "citypipe.example", 4.3, "Open now"], ["QuickFix Drains", "quickfix.example", 4.0, "Closes 8pm"]],
    ai: ["For an emergency tonight, call", [["Your Plumbing Co", true], [": open 24 hours,", false]], "with fixed call-out prices."],
  },
  pricing: {
    query: "best physiotherapist near me",
    you: ["Your Physio Studio", "yourphysio.example", 4.9, "Same-day slots"],
    others: [["MoveWell Physio", "movewell.example", 4.6, "Open today"], ["Active Spine Clinic", "activespine.example", 4.4, "Open today"], ["Core Rehab Centre", "corerehab.example", 4.2, "Closes 7pm"]],
    ai: ["For a sports injury, try", [["Your Physio Studio", true], [": same-day slots,", false]], "and highly rated for back pain."],
  },
  faq: {
    query: "vet open late near me",
    you: ["Your Vet Clinic", "yourvet.example", 4.9, "Open till 11pm"],
    others: [["Paws & Claws Vets", "pawsclaws.example", 4.5, "Open till 8pm"], ["Greenfield Animal Care", "greenfield.example", 4.4, "Open till 7pm"], ["Riverside Vets", "riverside.example", 4.1, "Closes 6pm"]],
    ai: ["For a late visit tonight, go to", [["Your Vet Clinic", true], [": open till 11pm,", false]], "with an emergency vet on site."],
  },
  contact: {
    query: "best brunch cafe near me",
    you: ["Your Cafe", "yourcafe.example", 4.8, "Brunch till 3pm"],
    others: [["The Daily Grind", "dailygrind.example", 4.6, "Open now"], ["Little Fern Cafe", "littlefern.example", 4.4, "Open now"], ["Corner Bakehouse", "cornerbake.example", 4.2, "Closes 2pm"]],
    ai: ["For a weekend brunch, I'd pick", [["Your Cafe", true], [": brunch till 3pm,", false]], "loved for its pancakes."],
  },
};

/* ------------------------------------------------------------------ Helpers */
function webglAvailable() {
  try {
    const c = document.createElement("canvas");
    return !!(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")));
  } catch (e) {
    return false;
  }
}
const isLight = () => document.documentElement.getAttribute("data-theme") === "light";

function palette() {
  return isLight()
    ? { card: "#FFFFFF", youCard: "#FFF8EA", line: "rgba(11,15,26,0.10)", shadow: "rgba(11,15,26,0.14)", ink: "#0B0F1A", muted: "#5E737A", chip: "rgba(11,15,26,0.06)", gold: "#C6A66B", goldText: "#8A6A32", onGold: "#0B0F1A", star: "#B8923F", rank: "#8A9AA0", rankTop: "#8A6A32" }
    : { card: "#151B28", youCard: "#241E14", line: "rgba(232,224,210,0.12)", shadow: "rgba(0,0,0,0.5)", ink: "#E8E0D2", muted: "#8C99A3", chip: "rgba(232,224,210,0.08)", gold: "#C6A66B", goldText: "#E3CC98", onGold: "#0B0F1A", star: "#C6A66B", rank: "#7D8A96", rankTop: "#E3CC98" };
}

function rr(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function pill(ctx, x, y, text, p, alignRight) {
  ctx.font = `700 21px ${SANS}`;
  const w = ctx.measureText(text).width + 32;
  const left = alignRight ? x - w : x;
  rr(ctx, left, y - 20, w, 40, 20);
  ctx.fillStyle = p.gold;
  ctx.fill();
  ctx.fillStyle = p.onGold;
  ctx.textBaseline = "middle";
  ctx.fillText(text, left + 16, y + 1);
  ctx.textBaseline = "alphabetic";
}

const stars = (r) => "★★★★★".slice(0, Math.round(r)) + "☆☆☆☆☆".slice(0, 5 - Math.round(r));

/* A flat panel whose face is drawn on a canvas; redraw() repaints it (theme change, typing). */
function panel(wU, hU, draw, pad = 30) {
  const c = document.createElement("canvas");
  c.width = Math.round(wU * PX) + pad * 2;
  c.height = Math.round(hU * PX) + pad * 2;
  const ctx = c.getContext("2d");
  const tex = new CanvasTexture(c);
  tex.colorSpace = SRGBColorSpace;
  tex.anisotropy = 4;
  const mat = new MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false });
  const mesh = new Mesh(new PlaneGeometry(c.width / PX, c.height / PX), mat);
  const W = c.width - pad * 2, H = c.height - pad * 2;
  mesh.userData.redraw = () => {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, c.width, c.height);
    ctx.translate(pad, pad);
    draw(ctx, W, H, palette());
    tex.needsUpdate = true;
  };
  mesh.userData.redraw();
  return mesh;
}

function drawCard([name, url, rating, note], you) {
  return (ctx, W, H, p) => {
    ctx.save();
    ctx.shadowColor = p.shadow; ctx.shadowBlur = 26; ctx.shadowOffsetY = 8;
    rr(ctx, 0, 0, W, H, 22);
    ctx.fillStyle = you ? p.youCard : p.card;
    ctx.fill();
    ctx.restore();
    rr(ctx, 1.5, 1.5, W - 3, H - 3, 21);
    ctx.lineWidth = you ? 3 : 1.5;
    ctx.strokeStyle = you ? p.gold : p.line;
    ctx.stroke();

    ctx.beginPath(); ctx.arc(52, H / 2, 26, 0, Math.PI * 2);
    ctx.fillStyle = you ? p.gold : p.chip; ctx.fill();
    ctx.fillStyle = you ? p.onGold : p.muted;
    ctx.font = `700 24px ${SANS}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(name[0], 52, H / 2 + 1);
    ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";

    ctx.fillStyle = p.muted; ctx.font = `400 22px ${SANS}`; ctx.fillText(url, 98, 44);
    ctx.fillStyle = you ? p.goldText : p.ink; ctx.font = `600 35px ${SANS}`; ctx.fillText(name, 98, 88);
    ctx.font = `400 23px ${SANS}`; ctx.fillStyle = p.star;
    const s = stars(rating);
    ctx.fillText(s, 98, 126);
    const sw = ctx.measureText(s).width;
    ctx.fillStyle = p.muted; ctx.fillText(`  ${rating.toFixed(1)} · ${note}`, 98 + sw, 126);
    if (you) pill(ctx, W - 26, 40, "Your business", p, true);
  };
}

/* ------------------------------------------------------------------ The scene */
class RankingScene {
  constructor(host, data) {
    this.host = host;
    this.data = data;
    this.n = data.others.length; // you start in the last slot (index n)
    this.state = { typed: 0, glow: 0, bubble: 0, link: 0, spark: 0, scroll: 0 };
    this.pointer = { x: 0, y: 0, tx: 0, ty: 0 };

    this.canvas = document.createElement("canvas");
    this.canvas.className = "web3d-canvas";
    this.canvas.setAttribute("aria-hidden", "true");
    host.appendChild(this.canvas);
    this.renderer = new WebGLRenderer({ canvas: this.canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, SMALL ? 1.75 : 2));
    this.renderer.setClearColor(0x000000, 0);
    this.scene = new Scene();
    this.camera = new PerspectiveCamera(30, 1, 0.1, 100);
    this.root = new Group();
    this.scene.add(this.root);

    this.build();
    this.timeline = this.buildTimeline();

    this.tick = this.tick.bind(this);
    new ResizeObserver(() => this.resize()).observe(host);
    this.resize();

    new IntersectionObserver((entries) => {
      this.visible = entries[0].isIntersecting;
      if (REDUCE) return;
      if (this.visible) { this.timeline.play(); this.start(); } else { this.timeline.pause(); }
    }, { rootMargin: "80px" }).observe(host);

    if (FINE && !REDUCE) {
      window.addEventListener("pointermove", (e) => {
        this.pointer.tx = (e.clientX / window.innerWidth) * 2 - 1;
        this.pointer.ty = (e.clientY / window.innerHeight) * 2 - 1;
      }, { passive: true });
    }
    new MutationObserver(() => { this.repaint(); this.renderOnce(); })
      .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

    if (REDUCE) {
      this.timeline.seek("hold").pause();
    } else {
      const trigger = host.closest(".hero") || host;
      gsap.to(this.state, { scroll: 1, ease: "none", scrollTrigger: { trigger, start: "top top", end: "bottom top", scrub: 0.8 } });
    }
    this.repaint();
    this.renderOnce();
    host.classList.add("is-3d");
  }

  slotY(i) {
    const top = this.contentH / 2;
    return top - BAR_H - 0.22 - CARD_H / 2 - i * (CARD_H + GAP);
  }

  build() {
    const d = this.data;
    const S = this.n + 1;
    this.contentH = BAR_H + 0.22 + S * CARD_H + (S - 1) * GAP;
    this.panels = [];

    // Search bar
    this.typedChars = -1;
    this.bar = panel(CARD_W, BAR_H, (ctx, W, H, p) => {
      ctx.save();
      ctx.shadowColor = p.shadow; ctx.shadowBlur = 22; ctx.shadowOffsetY = 6;
      rr(ctx, 0, 0, W, H, H / 2); ctx.fillStyle = p.card; ctx.fill();
      ctx.restore();
      rr(ctx, 1.5, 1.5, W - 3, H - 3, H / 2 - 1.5); ctx.lineWidth = 2; ctx.strokeStyle = p.gold; ctx.stroke();
      ctx.lineWidth = 3.5; ctx.strokeStyle = p.gold; ctx.lineCap = "round";
      ctx.beginPath(); ctx.arc(48, H / 2 - 4, 13, 0, Math.PI * 2); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(57, H / 2 + 5); ctx.lineTo(67, H / 2 + 15); ctx.stroke();
      const n = Math.max(0, this.typedChars);
      const text = d.query.slice(0, n);
      ctx.font = `500 32px ${SANS}`; ctx.fillStyle = p.ink;
      ctx.fillText(text, 92, H / 2 + 11);
      if (n < d.query.length) {
        const x = 92 + ctx.measureText(text).width + 4;
        ctx.fillStyle = p.gold; ctx.fillRect(x, H / 2 - 16, 3, 34);
      }
    });
    this.bar.position.set(0, this.contentH / 2 - BAR_H / 2, 0);
    this.root.add(this.bar);
    this.panels.push(this.bar);

    // Rank numbers (fixed per slot; the cards slide past them)
    for (let i = 0; i < S; i++) {
      const r = panel(0.62, CARD_H, (ctx, W, H, p) => {
        ctx.font = `600 ${i === 0 ? 50 : 40}px ${SERIF}`;
        ctx.fillStyle = i === 0 ? p.rankTop : p.rank;
        ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(`#${i + 1}`, W / 2, H / 2 + 2);
      }, 6);
      r.position.set(-CARD_W / 2 - 0.45, this.slotY(i), 0);
      this.root.add(r);
      this.panels.push(r);
    }

    // Competitor cards
    this.others = d.others.map((o, i) => {
      const g = new Group();
      const m = panel(CARD_W, CARD_H, drawCard(o, false));
      g.add(m);
      g.position.set(0, this.slotY(i), 0);
      this.root.add(g);
      this.panels.push(m);
      return g;
    });

    // Your card, with its glow and sparkle trail
    this.you = new Group();
    this.youCard = panel(CARD_W, CARD_H, drawCard(d.you, true));
    this.youCard.renderOrder = 2;
    this.you.add(this.youCard);
    this.panels.push(this.youCard);

    const gc = document.createElement("canvas");
    gc.width = 512; gc.height = 192;
    const gx = gc.getContext("2d");
    const grad = gx.createRadialGradient(256, 256, 10, 256, 256, 256);
    grad.addColorStop(0, "rgba(227,204,152,0.9)");
    grad.addColorStop(0.45, "rgba(198,166,107,0.35)");
    grad.addColorStop(1, "rgba(198,166,107,0)");
    gx.save(); gx.scale(1, 192 / 512); gx.fillStyle = grad; gx.fillRect(0, 0, 512, 512); gx.restore();
    const gtex = new CanvasTexture(gc); gtex.colorSpace = SRGBColorSpace;
    this.glow = new Mesh(new PlaneGeometry(CARD_W + 1.6, CARD_H + 1.3), new MeshBasicMaterial({ map: gtex, transparent: true, depthWrite: false, opacity: 0 }));
    this.glow.position.z = -0.04;
    this.glow.renderOrder = 1;
    this.you.add(this.glow);

    const sc = document.createElement("canvas");
    sc.width = sc.height = 32;
    const sx = sc.getContext("2d");
    const sg = sx.createRadialGradient(16, 16, 0, 16, 16, 16);
    sg.addColorStop(0, "rgba(255,240,205,1)"); sg.addColorStop(1, "rgba(198,166,107,0)");
    sx.fillStyle = sg; sx.fillRect(0, 0, 32, 32);
    const count = SMALL ? 40 : 70;
    this.sparkData = Array.from({ length: count }, () => this.newSpark({}));
    const sgeo = new BufferGeometry();
    sgeo.setAttribute("position", new BufferAttribute(new Float32Array(count * 3), 3));
    this.sparkMat = new PointsMaterial({ map: new CanvasTexture(sc), size: 0.09, transparent: true, depthWrite: false, opacity: 0, blending: AdditiveBlending });
    this.sparks = new Points(sgeo, this.sparkMat);
    this.sparks.position.z = -0.02;
    this.you.add(this.sparks);

    this.you.position.set(0, this.slotY(this.n), 0.06);
    this.root.add(this.you);

    // AI answer card
    this.bubble = panel(BUBBLE_W, BUBBLE_H, (ctx, W, H, p) => {
      ctx.save();
      ctx.shadowColor = p.shadow; ctx.shadowBlur = 34; ctx.shadowOffsetY = 12;
      rr(ctx, 0, 0, W, H, 28); ctx.fillStyle = p.card; ctx.fill();
      ctx.restore();
      rr(ctx, 1.5, 1.5, W - 3, H - 3, 27); ctx.lineWidth = 2.5; ctx.strokeStyle = p.gold; ctx.stroke();
      ctx.fillStyle = p.gold;
      ctx.beginPath();
      for (let k = 0; k < 8; k++) {
        const a = (k / 8) * Math.PI * 2, r = k % 2 ? 5 : 14;
        ctx.lineTo(46 + Math.cos(a) * r, 46 + Math.sin(a) * r);
      }
      ctx.fill();
      ctx.fillStyle = p.muted; ctx.font = `600 23px ${SANS}`; ctx.fillText("AI assistant", 70, 54);
      ctx.font = `400 29px ${SANS}`; ctx.fillStyle = p.ink;
      ctx.fillText(d.ai[0], 34, 112);
      let x = 34;
      d.ai[1].forEach(([t, strong]) => {
        ctx.font = `${strong ? 700 : 400} 29px ${SANS}`;
        ctx.fillStyle = strong ? p.goldText : p.ink;
        ctx.fillText(t, x, 152);
        x += ctx.measureText(t).width;
      });
      ctx.font = `400 29px ${SANS}`; ctx.fillStyle = p.ink;
      ctx.fillText(d.ai[2], 34, 192);
      pill(ctx, 34, 250, "★ Recommended", p, false);
    });
    this.bubble.renderOrder = 4;
    this.root.add(this.bubble);
    this.panels.push(this.bubble);

    this.linkMat = new MeshBasicMaterial({ color: 0xc6a66b, transparent: true, opacity: 0, depthWrite: false });
    this.cardMats = [this.youCard, ...this.others.map((g) => g.children[0])].map((m) => m.material);
  }

  newSpark(s) {
    s.x = (Math.random() - 0.5) * CARD_W;
    s.y = (Math.random() - 0.5) * CARD_H;
    s.vy = -(0.4 + Math.random() * 0.9);
    s.life = Math.random();
    return s;
  }

  // Bubble target and connector depend on the canvas shape.
  layout() {
    const bottom = this.slotY(this.n);
    if (this.narrow) {
      this.bubbleTarget = new Vector3(CARD_W / 2 - BUBBLE_W / 2 + 0.15, bottom + 0.2, 0.9);
      this.root.position.x = 0.2;
    } else {
      this.bubbleTarget = new Vector3(CARD_W / 2 - 0.05, this.slotY(Math.min(2, this.n)) - 0.2, 0.9);
      this.root.position.x = -0.55;
    }
    const b = this.bubbleTarget;
    const from = new Vector3(CARD_W / 2 - 0.1, this.slotY(0), 0.14);
    const to = new Vector3(b.x - BUBBLE_W / 2 + 0.35, b.y + BUBBLE_H / 2 - 0.02, b.z - 0.02);
    const mid = new Vector3(Math.max(from.x, to.x) + 0.18, (from.y + to.y) / 2 + 0.1, 0.55);
    if (this.link) { this.link.geometry.dispose(); this.root.remove(this.link); }
    this.linkSegs = 90;
    this.link = new Mesh(new TubeGeometry(new CatmullRomCurve3([from, mid, to]), this.linkSegs, 0.014, 8, false), this.linkMat);
    this.link.renderOrder = 3;
    this.root.add(this.link);
  }

  buildTimeline() {
    const s = this.state, n = this.n;
    const tl = gsap.timeline({ repeat: -1, paused: true });
    tl.set(s, { typed: 0, glow: 0, bubble: 0, link: 0, spark: 0 }, 0);
    tl.set(this.cardMats, { opacity: 0 }, 0);
    tl.set(this.you.position, { y: this.slotY(n), z: 0.06 }, 0);
    this.others.forEach((g, i) => tl.set(g.position, { y: this.slotY(i) }, 0));

    tl.to(s, { typed: 1, duration: 1.5, ease: "none" }, 0.3);
    tl.to(this.cardMats.slice(1).concat(this.cardMats[0]), { opacity: 1, duration: 0.45, stagger: 0.09, ease: "power2.out" }, 1.9);

    let at = 3.0;
    const steps = [...new Set([Math.floor(n / 2), 0])].filter((k) => k < n);
    steps.forEach((k) => {
      tl.to(s, { spark: 1, duration: 0.3 }, at);
      tl.to(this.you.position, { z: 0.5, duration: 0.3, ease: "power2.out" }, at);
      tl.to(this.you.position, { y: this.slotY(k), duration: 0.9, ease: "power3.inOut" }, at + 0.2);
      this.others.forEach((g, i) => tl.to(g.position, { y: this.slotY(i >= k ? i + 1 : i), duration: 0.9, ease: "power3.inOut" }, at + 0.2));
      tl.to(this.you.position, { z: 0.14, duration: 0.35, ease: "power2.in" }, at + 1.1);
      tl.to(s, { spark: 0, duration: 0.5 }, at + 1.1);
      at += 1.6;
    });

    tl.to(s, { glow: 1, duration: 0.6 }, at);
    tl.to(s, { link: 1, duration: 0.6, ease: "power2.inOut" }, at + 0.3);
    tl.to(s, { bubble: 1, duration: 0.7, ease: "back.out(1.5)" }, at + 0.6);
    tl.addLabel("hold", at + 1.4);
    tl.to({}, { duration: 3.6 }, at + 1.4);
    tl.addLabel("out", at + 5.0);
    tl.to(this.cardMats, { opacity: 0, duration: 0.6 }, "out");
    tl.to(s, { bubble: 0, link: 0, glow: 0, duration: 0.5 }, "out");
    tl.to(s, { typed: 0, duration: 0.4 }, "out+=0.3");
    return tl;
  }

  repaint() {
    this.panels.forEach((m) => m.userData.redraw());
    const light = isLight();
    this.glow.material.blending = light ? NormalBlending : AdditiveBlending;
    this.sparkMat.blending = light ? NormalBlending : AdditiveBlending;
    this.sparkMat.color.set(light ? "#B8923F" : "#ffffff");
    this.linkMat.color.set(light ? "#B08D52" : "#C6A66B");
    [this.glow.material, this.sparkMat].forEach((m) => (m.needsUpdate = true));
  }

  resize() {
    const w = this.host.clientWidth || 1, h = this.host.clientHeight || 1;
    this.renderer.setSize(w, h, false);
    const aspect = w / h;
    this.camera.aspect = aspect;
    const narrow = aspect < 1.15;
    if (narrow !== this.narrow) { this.narrow = narrow; this.layout(); }
    const t = Math.tan((this.camera.fov * Math.PI) / 360);
    const W = narrow ? 5.3 : 7.0, H = this.contentH + 0.5;
    this.camera.position.set(0, 0, Math.max(H / 2 / t, W / 2 / (t * aspect)) * 1.02);
    this.camera.lookAt(0, 0, 0);
    this.camera.updateProjectionMatrix();
    this.renderOnce();
  }

  start() {
    if (this.running) return;
    this.running = true;
    this.last = performance.now();
    requestAnimationFrame(this.tick);
  }

  tick(now) {
    if (!this.visible || REDUCE) { this.running = false; return; }
    const dt = Math.min(0.05, (now - this.last) / 1000);
    this.last = now;
    this.update(dt, now / 1000);
    this.renderer.render(this.scene, this.camera);
    requestAnimationFrame(this.tick);
  }

  renderOnce() {
    if (!this.link) return;
    this.update(0, performance.now() / 1000);
    this.renderer.render(this.scene, this.camera);
  }

  update(dt, time) {
    const s = this.state, t = REDUCE ? 0 : time;
    const p = this.pointer;
    p.x += (p.tx - p.x) * 0.05;
    p.y += (p.ty - p.y) * 0.05;

    const chars = Math.round(s.typed * this.data.query.length);
    if (chars !== this.typedChars) { this.typedChars = chars; this.bar.userData.redraw(); }

    // Gentle 3D tilt: slight turn, follows the pointer, eases flatter as you scroll
    this.root.rotation.y = (this.narrow ? -0.12 : -0.26) + p.x * 0.07 + s.scroll * 0.18;
    this.root.rotation.x = 0.1 + p.y * 0.05 - s.scroll * 0.08;
    this.root.position.y = s.scroll * 0.6;

    this.glow.material.opacity = s.glow * (REDUCE ? 0.6 : 0.5 + Math.sin(t * 2.2) * 0.12) * (isLight() ? 0.55 : 1);

    const b = s.bubble;
    this.bubble.visible = b > 0.002;
    const start = new Vector3(CARD_W / 2 - 0.4, this.you.position.y, 0.3);
    this.bubble.position.lerpVectors(start, this.bubbleTarget, Math.min(1, b));
    this.bubble.position.y += REDUCE ? 0 : Math.sin(t * 1.3) * 0.03 * b;
    this.bubble.scale.setScalar(0.6 + 0.4 * b);
    this.bubble.material.opacity = Math.min(1, b * 1.3);

    this.link.visible = s.link > 0.002;
    this.link.geometry.setDrawRange(0, Math.floor(this.linkSegs * s.link) * 8 * 6);
    this.linkMat.opacity = 0.9 * Math.min(1, s.link * 2) * Math.min(1, s.glow + 0.2);

    this.sparkMat.opacity = 0.9 * s.spark;
    const arr = this.sparks.geometry.attributes.position.array;
    this.sparkData.forEach((sp, k) => {
      sp.life += dt * 0.9;
      sp.y += sp.vy * dt;
      if (sp.life > 1) { this.newSpark(sp); sp.life = 0; }
      arr[k * 3] = sp.x;
      arr[k * 3 + 1] = sp.y - CARD_H * 0.2;
      arr[k * 3 + 2] = 0;
    });
    this.sparks.geometry.attributes.position.needsUpdate = true;
  }
}

/* ------------------------------------------------------------------ Boot */
async function boot() {
  const hosts = [...document.querySelectorAll("[data-web3d]")].filter((h) => h.offsetParent !== null);
  if (!hosts.length || !webglAvailable()) return;
  try {
    await Promise.all([document.fonts.load(`600 35px ${SANS}`), document.fonts.load(`400 29px ${SANS}`), document.fonts.load(`700 29px ${SANS}`), document.fonts.load(`600 40px ${SERIF}`)]);
  } catch (e) { /* draw with fallback fonts */ }
  document.documentElement.classList.add("has-3d");
  hosts.forEach((host) => {
    try {
      const key = host.dataset.web3d === "rank" ? "home" : host.dataset.variant;
      new RankingScene(host, SCENES[key] || SCENES.home);
    } catch (e) {
      document.documentElement.classList.remove("has-3d");
      console.warn("3D layer unavailable:", e && e.message);
    }
  });
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
else boot();
