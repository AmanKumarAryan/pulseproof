# PulseProof explainer video

35-second product film for the landing page, built with [HyperFrames](https://hyperframes.heygen.com/)
(HTML + GSAP rendered to MP4 in headless Chrome). Everything is in `index.html`: seven scenes, one
paused GSAP timeline registered as `window.__timelines["main"]`.

| Time | Scene |
| --- | --- |
| 0-4 s | Title and pulse line |
| 4-9 s | The problem: feed video, pixel detector says "looks real" |
| 9-15 s | Biology: 24 skin patches, in phase (real) vs out of phase (AI) |
| 15-21 s | Six models in parallel |
| 21-28 s | Agent debate and the 60/40 score split |
| 28-32 s | Verdict and browser extension |
| 32-35 s | End card |

## Render

Needs Node 22.19+ and FFmpeg. Run from this folder:

```bash
npx hyperframes lint
npx hyperframes render -f 30 -q delivery -o ../frontend/public/media/explainer.mp4
ffmpeg -y -ss 3.3 -i ../frontend/public/media/explainer.mp4 -frames:v 1 -q:v 2 ../frontend/public/media/explainer-poster.jpg
```

The render is about 5 MB. If a later edit pushes it past 8 MB, re-encode:

```bash
ffmpeg -i in.mp4 -c:v libx264 -crf 28 -preset slow -pix_fmt yuv420p -movflags +faststart -an out.mp4
```

Preview while editing: `npx hyperframes preview`, or stills with `npx hyperframes snapshot --at 2,7,12`.
