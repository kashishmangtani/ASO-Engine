# "Missing" poster (UI option 3, prototype)

Hero concept: a worn missing-person poster for the visitor's business.
Everything is code: no video model, no stock footage, no real AI brand.

| File | What it is |
|---|---|
| `poster.html` + `poster.js` | 10 s seamless hero loop. Deterministic `window.seek(t)` engine. Open it, press Space to play, ←/→ to step, R to replay. `?name=Acme+Dental` personalises it. |
| `render.js` | Frame-by-frame render (Node Playwright + ffmpeg). `node render.js probe 1 3 6` · `draft` · `full` (1920×1080) · `li` (1080×1350 LinkedIn). `NAME="Acme" node render.js full` for a named version. |
| `make.html` + `make.js` + `make.css` | Shareable poster maker: type a business name and city, download a 1080×1350 PNG. Canvas only, text is filtered, no inline scripts. |
| `fonts/` | Archivo, Inter, Newsreader, Special Elite (SIL OFL). |

Beats: 0.6 s poster slaps on and is stapled · 1.1 s MISSING rises · 1.5 s shopfront drawn, "?" · 2.8 s name types in · 3.5 s LAST SEEN / NOT SEEN / IF FOUND · 5.7 s gold stamp "NOT IN THE AI ANSWER" · 6.4 s tabs flutter, "Free AI check" tab tears off · 8.6 s staples give, poster falls · 10 s empty wall = frame 0.

Every on-screen claim is generic and labelled "Illustration"; no statistics.
Renders go to `out/` (git-ignored).
