// Render the Missing poster loop frame by frame (Node Playwright + ffmpeg).
// node render.js probe 0.3 1.3 ...   -> out/probe/sheet.png
// node render.js draft               -> out/draft.mp4 (960x540)
// node render.js full                -> out/missing-poster.mp4 (1920x1080, 3 subframes)
// node render.js li                  -> out/missing-poster-4x5.mp4 (1080x1350)
// NAME="Acme Dental" node render.js full
const { chromium } = require('playwright');
const http = require('http'), fs = require('fs'), path = require('path'), { execFileSync } = require('child_process');
const HERE = __dirname, OUT = path.join(HERE, 'out'), PORT = 8791, FPS = 30, D = 10;
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2' };
const srv = http.createServer((req, res) => {
  const p = path.join(HERE, decodeURIComponent(new URL(req.url, 'http://x').pathname));
  if (!p.startsWith(HERE) || !fs.existsSync(p) || fs.statSync(p).isDirectory()) { res.writeHead(404); return res.end(); }
  res.writeHead(200, { 'Content-Type': TYPES[path.extname(p)] || 'application/octet-stream' }); fs.createReadStream(p).pipe(res);
});
const ff = (args) => execFileSync('ffmpeg', ['-y', '-loglevel', 'error', ...args], { stdio: 'inherit' });

async function frames(times, dir, w = 1920, h = 1080, sub = 1) {
  fs.rmSync(dir, { recursive: true, force: true }); fs.mkdirSync(dir, { recursive: true });
  const q = new URLSearchParams({ render: '1' }); if (process.env.NAME) q.set('name', process.env.NAME);
  const b = await chromium.launch({ args: ['--font-render-hinting=none', '--force-color-profile=srgb'] });
  const pg = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
  await pg.goto(`http://127.0.0.1:${PORT}/poster.html?${q}`);
  await pg.waitForFunction('window.ready === true');
  await pg.evaluate(([w, h]) => { const s = document.getElementById('stage'); s.style.width = w + 'px'; s.style.height = h + 'px'; }, [w, h]);
  for (let i = 0; i < times.length; i++) {
    for (let k = 0; k < sub; k++) {
      await pg.evaluate((t) => window.seek(t), times[i] + (k / sub) * (0.5 / FPS));
      await pg.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
      await pg.screenshot({ path: path.join(dir, sub === 1 ? `f${String(i).padStart(5, '0')}.png` : `s${k}_${String(i).padStart(5, '0')}.png`) });
    }
  }
  await b.close();
}
function encode(pattern, dst, crf, extra = '', preset = 'slow', inputs = null) {
  const vf = (extra ? extra + ',' : '') + 'scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p';
  ff([...(inputs || ['-framerate', String(FPS), '-i', pattern]), ...(inputs ? ['-filter_complex', vf] : ['-vf', vf]),
    '-c:v', 'libx264', '-preset', preset, '-crf', String(crf), '-color_range', 'tv', '-colorspace', 'bt709',
    '-color_primaries', 'bt709', '-color_trc', 'bt709', '-movflags', '+faststart', '-an', dst]);
}
(async () => {
  const mode = process.argv[2] || 'draft';
  await new Promise((r) => srv.listen(PORT, '127.0.0.1', r));
  const times = Array.from({ length: D * FPS }, (_, i) => i / FPS);
  try {
    if (mode === 'probe') {
      const ts = process.argv.slice(3).map(Number); const dir = path.join(OUT, 'probe');
      await frames(ts, dir); const c = Math.min(4, ts.length);
      ff(['-i', path.join(dir, 'f%05d.png'), '-vf', `scale=640:-1,tile=${c}x${Math.ceil(ts.length / c)}`, '-frames:v', '1', path.join(dir, 'sheet.png')]);
      console.log(path.join(dir, 'sheet.png'));
    } else if (mode === 'draft') {
      const dir = path.join(OUT, 'frames_draft'); await frames(times, dir);
      encode(path.join(dir, 'f%05d.png'), path.join(OUT, 'draft.mp4'), 23, 'scale=960:540', 'veryfast');
      fs.rmSync(dir, { recursive: true }); console.log(path.join(OUT, 'draft.mp4'));
    } else {
      const [w, h, name] = mode === 'li' ? [1080, 1350, 'missing-poster-4x5.mp4'] : [1920, 1080, 'missing-poster.mp4'];
      const dir = path.join(OUT, 'frames_' + mode), S = 3; await frames(times, dir, w, h, S);
      const inputs = []; for (let k = 0; k < S; k++) inputs.push('-framerate', String(FPS), '-i', path.join(dir, `s${k}_%05d.png`));
      const mix = Array.from({ length: S }, (_, k) => `[${k}:v]`).join('') + `blend=all_expr='(A+B)/2'`;
      const blendf = S === 3 ? `[0:v][1:v][2:v]mix=inputs=3` : mix;
      encode(null, path.join(OUT, name), 20, blendf, 'slow', inputs);
      fs.rmSync(dir, { recursive: true }); console.log(path.join(OUT, name));
    }
  } finally { srv.close(); }
})();
