// Personalised Missing poster drawn on a canvas; text only, no HTML injection.
(() => {
  const cv = document.getElementById("cv"), ctx = cv.getContext("2d");
  const biz = document.getElementById("biz"), city = document.getElementById("city");
  const W = 1080, H = 1350, PAPER = "#F1ECE0", INK = "#121826", MUTED = "#5E6472", GOLD = "#8C6A2F";
  const clean = (s, n) => s.replace(/[^\p{L}\p{N} &'.\-]/gu, "").trim().slice(0, n);

  // seeded noise texture, built once
  let s = 1210; const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
  const grain = document.createElement("canvas"); grain.width = W; grain.height = H;
  const g = grain.getContext("2d"), img = g.createImageData(W, H);
  for (let i = 0; i < img.data.length; i += 4) { const v = 120 + rnd() * 60; img.data[i] = v; img.data[i+1] = v * 0.95; img.data[i+2] = v * 0.85; img.data[i+3] = 18; }
  g.putImageData(img, 0, 0);

  const fit = (text, font, max, size, st = "normal") => { do { ctx.font = font.replace("#", size); ctx.fontStretch = st; size -= 2; } while (ctx.measureText(text).width > max && size > 20); };

  function draw() {
    const name = (clean(biz.value, 28) || "Your Business").toUpperCase();
    const where = clean(city.value, 24);
    ctx.fillStyle = "#0B0F1A"; ctx.fillRect(0, 0, W, H);
    ctx.save(); ctx.translate(W / 2, H / 2); ctx.rotate(-1.5 * Math.PI / 180);
    const pw = 860, ph = 1200; ctx.translate(-pw / 2, -ph / 2);
    ctx.shadowColor = "rgba(0,0,0,.5)"; ctx.shadowBlur = 40; ctx.shadowOffsetY = 18;
    ctx.fillStyle = PAPER; ctx.fillRect(0, 0, pw, ph); ctx.shadowColor = "transparent";
    ctx.drawImage(grain, 0, 0, pw, ph);
    ctx.fillStyle = INK; ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
    fit("MISSING", "900 #px Archivo", pw - 80, 300, "condensed"); ctx.fillText("MISSING", pw / 2, 230);
    // photo frame + shopfront
    ctx.setLineDash([14, 10]); ctx.lineWidth = 3; ctx.strokeRect(100, 280, pw - 200, 340); ctx.setLineDash([]);
    ctx.lineWidth = 4; ctx.lineJoin = "round"; ctx.beginPath();
    const ox = pw / 2 - 160, oy = 330;
    ctx.moveTo(ox + 20, oy + 230); ctx.lineTo(ox + 20, oy + 90); ctx.lineTo(ox + 300, oy + 90); ctx.lineTo(ox + 300, oy + 230);
    ctx.moveTo(ox, oy + 90); ctx.lineTo(ox + 25, oy + 35); ctx.lineTo(ox + 295, oy + 35); ctx.lineTo(ox + 320, oy + 90); ctx.closePath();
    for (let i = 0; i < 6; i++) { ctx.moveTo(ox + 25 + i * 50, oy + 35); ctx.lineTo(ox + 50 + i * 50, oy + 90); }
    ctx.moveTo(ox + 60, oy + 230); ctx.lineTo(ox + 60, oy + 130); ctx.lineTo(ox + 125, oy + 130); ctx.lineTo(ox + 125, oy + 230);
    ctx.rect(ox + 170, oy + 130, 95, 60); ctx.moveTo(ox - 25, oy + 230); ctx.lineTo(ox + 345, oy + 230); ctx.stroke();
    ctx.font = "900 50px Archivo"; ctx.fillText("?", ox + 217, oy + 178);
    ctx.fillStyle = MUTED; ctx.font = "22px 'Special Elite'"; ctx.fillText("NO PHOTO ON FILE", pw / 2, 660);
    ctx.fillStyle = INK; fit(name, "#px 'Special Elite'", pw - 120, 70); ctx.fillText(name, pw / 2, 750);
    ctx.textAlign = "left"; ctx.font = "32px 'Special Elite'";
    const lines = [where ? `LAST SEEN: page 1 of Google, ${where}` : "LAST SEEN: page 1 of Google",
                   "NOT SEEN: in any AI answer", "IF FOUND: run a free AI check"];
    lines.forEach((l, i) => { fit(l, "#px 'Special Elite'", pw - 180, 32); ctx.fillText(l, 90, 830 + i * 50); });
    // stamp
    ctx.save(); ctx.translate(pw / 2, 450); ctx.rotate(-7 * Math.PI / 180);
    ctx.globalCompositeOperation = "multiply"; ctx.strokeStyle = GOLD; ctx.fillStyle = GOLD;
    ctx.lineWidth = 7; ctx.strokeRect(-330, -62, 660, 124); ctx.lineWidth = 3; ctx.strokeRect(-320, -52, 640, 104);
    ctx.textAlign = "center"; fit("NOT IN THE AI ANSWER", "800 #px Archivo", 600, 72, "condensed"); ctx.fillText("NOT IN THE AI ANSWER", 0, 12);
    ctx.fontStretch = "normal";
    ctx.font = "600 22px Inter"; ctx.fillText("C H E C K E D   B Y   C U S T O M E R S ,   D A I L Y", 0, 46);
    ctx.restore();
    // tear-off tabs
    ctx.strokeStyle = "#B9B0A0"; ctx.setLineDash([8, 6]); ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(0, ph - 200); ctx.lineTo(pw, ph - 200); ctx.stroke();
    const n = 8, tw = pw / n;
    for (let i = 1; i < n; i++) { ctx.beginPath(); ctx.moveTo(i * tw, ph - 200); ctx.lineTo(i * tw, ph); ctx.stroke(); }
    ctx.setLineDash([]); ctx.fillStyle = INK; ctx.font = "22px 'Special Elite'"; ctx.textAlign = "center";
    for (let i = 0; i < n; i++) { ctx.save(); ctx.translate(i * tw + tw / 2 + 8, ph - 100); ctx.rotate(-Math.PI / 2); ctx.fillText("Free AI check", 0, 0); ctx.restore(); }
    ctx.restore();
    ctx.fillStyle = "#A7ACB8"; ctx.font = "500 20px Inter"; ctx.textAlign = "right"; ctx.fillText("Illustration", W - 30, H - 24);
  }

  biz.addEventListener("input", draw); city.addEventListener("input", draw);
  document.getElementById("dl").addEventListener("click", () => {
    const a = document.createElement("a");
    a.download = "missing-" + ((clean(biz.value, 28) || "your-business").toLowerCase().replace(/[^a-z0-9]+/g, "-")) + ".png";
    a.href = cv.toDataURL("image/png"); a.click();
  });
  document.fonts.load("900 100px Archivo").then(() => document.fonts.ready).then(draw);
  draw();
})();
