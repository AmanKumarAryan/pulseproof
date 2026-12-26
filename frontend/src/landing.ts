// PulseProof landing page: motion, the pulse lab simulation, and the interactive sections.

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const C = { ink: "#0a0a0a", muted: "#a5a29c", line: "#e9e9e7", sky: "#0ea5e9", sky2: "#38bdf8", fake: "#e5484d", real: "#30a46c" };

function fitCanvas(c: HTMLCanvasElement) {
  const r = c.getBoundingClientRect();
  const d = Math.min(2, devicePixelRatio || 1);
  const w = Math.max(1, Math.round(r.width * d)), h = Math.max(1, Math.round(r.height * d));
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  const g = c.getContext("2d")!;
  g.setTransform(d, 0, 0, d, 0, 0);
  return { g, w: r.width, h: r.height };
}

// ---------- scroll: reveal, progress, nav ----------

const io = new IntersectionObserver((es) => es.forEach((e) => {
  if (!e.isIntersecting) return;
  const el = e.target as HTMLElement;
  const sibs = [...(el.parentElement?.children ?? [])].filter((x) => x.hasAttribute("data-reveal"));
  el.style.transitionDelay = `${Math.min(sibs.indexOf(el), 6) * 70}ms`;
  el.classList.add("in");
  io.unobserve(el);
}), { rootMargin: "0px 0px -8% 0px" });
document.querySelectorAll("[data-reveal]").forEach((el) => io.observe(el));

const navLinks = [...document.querySelectorAll<HTMLAnchorElement>(".nav-links a")];
const sections = navLinks.map((a) => document.querySelector<HTMLElement>(a.getAttribute("href")!)!);
function onScroll() {
  const y = scrollY, max = document.documentElement.scrollHeight - innerHeight;
  $("progress").style.width = `${(y / Math.max(1, max)) * 100}%`;
  $("nav").classList.toggle("scrolled", y > 8);
  let cur = -1;
  sections.forEach((s, i) => { if (s && s.getBoundingClientRect().top < innerHeight * 0.4) cur = i; });
  navLinks.forEach((a, i) => a.classList.toggle("active", i === cur));
}
addEventListener("scroll", onScroll, { passive: true });
onScroll();

// ---------- pulse lab ----------

type Patch = { x: number; y: number; f: number; ph: number; amp: number; noise: number };
const PATCH_XY: [number, number][] = [
  // forehead 8
  [-.42, -.62], [-.25, -.68], [-.08, -.71], [.08, -.71], [.25, -.68], [.42, -.62], [-.18, -.52], [.18, -.52],
  // left cheek 6, right cheek 6
  [-.52, -.02], [-.40, .08], [-.56, .16], [-.42, .24], [-.30, .14], [-.50, .32],
  [.52, -.02], [.40, .08], [.56, .16], [.42, .24], [.30, .14], [.50, .32],
  // nose 2, chin 2
  [-.06, .02], [.06, .02], [-.1, .72], [.1, .72],
];
let mode: "real" | "fake" = "real";
let hoverPatch = -1;
const TRACE = [1, 4, 9, 15, 20, 22];
let patches: Patch[] = [];
function makePatches() {
  const hr = 72 / 60;
  patches = PATCH_XY.map(([x, y]) => mode === "real"
    ? { x, y, f: hr * (1 + (Math.random() - .5) * .01), ph: (Math.random() - .5) * .35, amp: .8 + Math.random() * .2, noise: .12 }
    : { x, y, f: .7 + Math.random() * 1.5, ph: Math.random() * Math.PI * 2, amp: .3 + Math.random() * .6, noise: .55 });
}
makePatches();
const noiseSeed = PATCH_XY.map(() => Math.random() * 100);
const sig = (p: Patch, i: number, t: number) => {
  const beat = Math.sin(2 * Math.PI * p.f * t + p.ph);
  const sharp = Math.sign(beat) * Math.pow(Math.abs(beat), .7);
  const n = Math.sin(t * 7.3 + noiseSeed[i]) * .5 + Math.sin(t * 13.1 + noiseSeed[i] * 2) * .5;
  return p.amp * sharp + p.noise * n;
};

const face = $<HTMLCanvasElement>("face"), waves = $<HTMLCanvasElement>("waves");
function patchPos(i: number, w: number, h: number) {
  const cx = w / 2, cy = h * .52, rx = w * .3, ry = h * .4;
  return [cx + PATCH_XY[i][0] * rx, cy + PATCH_XY[i][1] * ry];
}
face.addEventListener("mousemove", (e) => {
  const r = face.getBoundingClientRect();
  const mx = e.clientX - r.left, my = e.clientY - r.top;
  let best = -1, bd = 22 * 22;
  PATCH_XY.forEach((_, i) => { const [x, y] = patchPos(i, r.width, r.height); const d = (x - mx) ** 2 + (y - my) ** 2; if (d < bd) { bd = d; best = i; } });
  hoverPatch = best;
});
face.addEventListener("mouseleave", () => (hoverPatch = -1));

function drawFace(t: number) {
  const { g, w, h } = fitCanvas(face);
  g.clearRect(0, 0, w, h);
  const cx = w / 2, cy = h * .52, rx = w * .3, ry = h * .4;
  g.strokeStyle = "#cfcfcb"; g.lineWidth = 1.2;
  g.beginPath(); g.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2); g.stroke();
  g.beginPath(); g.moveTo(cx - rx * .55, cy + ry * .98); g.quadraticCurveTo(cx, cy + ry * 1.25, cx + rx * .55, cy + ry * .98); g.stroke();
  g.strokeStyle = "#bdbdb8";
  for (const s of [-1, 1]) {
    g.beginPath(); g.ellipse(cx + s * rx * .36, cy - ry * .28, rx * .14, ry * .045, 0, 0, Math.PI * 2); g.stroke();
    g.beginPath(); g.moveTo(cx + s * rx * .22, cy - ry * .42); g.quadraticCurveTo(cx + s * rx * .36, cy - ry * .48, cx + s * rx * .52, cy - ry * .4); g.stroke();
  }
  g.beginPath(); g.moveTo(cx, cy - ry * .18); g.lineTo(cx - rx * .08, cy + ry * .12); g.lineTo(cx + rx * .04, cy + ry * .14); g.stroke();
  g.beginPath(); g.moveTo(cx - rx * .24, cy + ry * .45); g.quadraticCurveTo(cx, cy + ry * .53, cx + rx * .24, cy + ry * .45); g.stroke();
  // mesh hint
  g.strokeStyle = "rgba(14,165,233,.12)"; g.lineWidth = 1;
  for (let i = 0; i < 24; i++) for (let j = i + 1; j < 24; j++) {
    const [x1, y1] = patchPos(i, w, h), [x2, y2] = patchPos(j, w, h);
    if ((x1 - x2) ** 2 + (y1 - y2) ** 2 < (w * .13) ** 2) { g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke(); }
  }
  patches.forEach((p, i) => {
    const [x, y] = patchPos(i, w, h);
    const v = (sig(p, i, t) + 1.2) / 2.4;
    const col = mode === "real" ? C.sky : C.fake;
    g.globalAlpha = .12 + .3 * v; g.fillStyle = col;
    g.beginPath(); g.arc(x, y, 7 + 7 * v, 0, Math.PI * 2); g.fill();
    g.globalAlpha = 1; g.fillStyle = i === hoverPatch ? C.ink : col;
    g.beginPath(); g.arc(x, y, i === hoverPatch ? 4.5 : 3, 0, Math.PI * 2); g.fill();
    if (TRACE.includes(i) || i === hoverPatch) { g.strokeStyle = i === hoverPatch ? C.ink : "rgba(10,10,10,.25)"; g.lineWidth = 1; g.beginPath(); g.arc(x, y, 9, 0, Math.PI * 2); g.stroke(); }
  });
  // background control patches
  g.strokeStyle = "#d6d6d2"; g.setLineDash([3, 3]);
  [[.08, .1], [.92, .1], [.06, .86], [.94, .86]].forEach(([u, v]) => g.strokeRect(u * w - 9, v * h - 9, 18, 18));
  g.setLineDash([]);
  g.fillStyle = C.muted; g.font = "500 10px JetBrains Mono, monospace"; g.fillText("BG", .08 * w - 7, .1 * h + 22);
}

function drawWaves(t: number) {
  const { g, w, h } = fitCanvas(waves);
  g.clearRect(0, 0, w, h);
  const span = 4, ids = hoverPatch >= 0 && !TRACE.includes(hoverPatch) ? [...TRACE.slice(0, 5), hoverPatch] : TRACE;
  g.strokeStyle = C.line; g.lineWidth = 1;
  for (let s = 0; s <= span; s++) { const x = (s / span) * w; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke(); }
  ids.forEach((pi, k) => {
    const p = patches[pi];
    const hl = hoverPatch === pi;
    g.strokeStyle = hl ? C.ink : mode === "real" ? C.sky : [C.fake, "#f08c8f", "#b33a3e", "#f4a7a9", "#d0585c", "#8d2f32"][k];
    g.globalAlpha = hoverPatch >= 0 && !hl ? .25 : mode === "real" ? .55 + k * .07 : .8;
    g.lineWidth = hl ? 2.2 : 1.5;
    g.beginPath();
    for (let x = 0; x <= w; x += 2) {
      const tt = t - span + (x / w) * span;
      const y = h / 2 - sig(p, pi, tt) * h * .34;
      x === 0 ? g.moveTo(x, y) : g.lineTo(x, y);
    }
    g.stroke();
  });
  g.globalAlpha = 1;
  g.fillStyle = C.muted; g.font = "500 10px JetBrains Mono, monospace";
  g.fillText(mode === "real" ? "6 patches · peaks line up" : "6 patches · peaks scatter", 6, 12);
}

let metricT = 0;
function updateMetrics(t: number) {
  if (t - metricT < .5) return;
  metricT = t;
  let re = 0, im = 0;
  const fs = patches.map((p) => p.f).sort((a, b) => a - b), med = fs[12];
  // phase at a common time, relative to the median-frequency patch
  patches.forEach((p) => { const a = 2 * Math.PI * (p.f - med) * t + p.ph; re += Math.cos(a); im += Math.sin(a); });
  const coh = Math.hypot(re, im) / patches.length;
  const agree = patches.filter((p) => Math.abs(p.f - med) < .08).length;
  $("m-coh").textContent = coh.toFixed(2);
  $("m-coh-bar").style.width = `${coh * 100}%`;
  $("m-agree").innerHTML = `${agree} <small>/ 24</small>`;
  $("m-hr").innerHTML = mode === "real" ? `${Math.round(72 + Math.sin(t / 3) * 2)} <small>bpm</small>` : `— <small>no consensus</small>`;
  $("m-verdict").textContent = mode === "real" ? "Consistent heartbeat" : "No consistent heartbeat";
}

document.querySelectorAll<HTMLButtonElement>("#lab-seg button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("#lab-seg button").forEach((x) => x.classList.toggle("on", x === b));
  mode = b.dataset.mode as "real" | "fake";
  (document.querySelector(".lab") as HTMLElement).dataset.mode = mode;
  makePatches(); metricT = -1;
}));
// auto-toggle once to show the contrast, unless the user already clicked
let userTouched = false;
$("lab-seg").addEventListener("click", () => (userTouched = true), { capture: true });
setTimeout(() => { if (!userTouched) (document.querySelector('#lab-seg [data-mode="fake"]') as HTMLButtonElement).click(); userTouched = false; }, 6500);
setTimeout(() => { if (!userTouched) (document.querySelector('#lab-seg [data-mode="real"]') as HTMLButtonElement).click(); }, 12500);

// ---------- film ----------

const film = $<HTMLVideoElement>("film-video");
$("film-play").addEventListener("click", () => { film.controls = true; film.muted = true; film.play(); });
film.addEventListener("play", () => film.parentElement!.classList.add("playing"));
film.addEventListener("error", () => { $("film-missing").hidden = false; $("film-play").hidden = true; });
new IntersectionObserver(([e]) => { if (!e.isIntersecting && !film.paused) film.pause(); }, { threshold: .2 }).observe(film);

// ---------- how it works: sticky pipeline ----------

const steps = [...document.querySelectorAll<HTMLElement>(".step")];
function lightPipe(n: number) {
  document.querySelectorAll<SVGElement>("#pipe [data-node]").forEach((el) => {
    const k = +el.dataset.node!;
    el.classList.toggle("lit", k <= n);
    el.classList.toggle("cur", el.classList.contains("pn") && (k === n || (n === 3 && k === 2 && false)));
  });
}
const stepIO = new IntersectionObserver((es) => es.forEach((e) => {
  if (!e.isIntersecting) return;
  const n = +(e.target as HTMLElement).dataset.step!;
  steps.forEach((s, i) => s.classList.toggle("on", i === n));
  lightPipe(n === 2 ? 2 : n === 3 ? 3 : n);
  if (n === 3) document.querySelector('#pipe .pn[data-node="2"]')?.classList.add("lit");
}), { rootMargin: "-45% 0px -45% 0px" });
steps.forEach((s) => stepIO.observe(s));
lightPipe(0); steps[0]?.classList.add("on");

// ---------- models browser ----------

const ICON: Record<string, string> = {
  bio: '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
  phys: '<circle cx="12" cy="12" r="8"/><path d="M12 4v16M4 12h16"/>',
  reason: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9l5 3-5 3z"/>',
  pixel: '<rect x="4" y="4" width="7" height="7"/><rect x="13" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/>',
  path: '<path d="M4 18c4-10 8 4 16-12"/><circle cx="4" cy="18" r="1.5"/><circle cx="20" cy="6" r="1.5"/>',
  prov: '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h5"/>',
};
type Model = { id: string; name: string; short: string; src: string; what: string; real: string; fake: string; weights: [string, string][]; viz: (g: CanvasRenderingContext2D, w: number, h: number, t: number) => void };
const MODELS: Model[] = [
  { id: "bio", name: "Biology model", short: "Remote pulse from 24 skin patches", src: "MediaPipe 478 landmarks · POS rPPG (Wang et al., IEEE TBME 2017) · idea from FakeCatcher (TPAMI 2020)",
    what: "Tracks the face, reads the tiny colour change of blood flow in 24 skin patches and 4 background patches, then asks: do the patches agree on one heart rate, are their waves in phase, and is the skin pulse stronger than any 'pulse' in the background?",
    real: "One heart rate, in phase across the face, 40–180 bpm, stronger than the background.", fake: "Patches disagree or drift out of phase, or the background pulses as much as the skin.",
    weights: [["fake", "no pulse in a good-quality face → FAKE 0.45"], ["real", "consistent heartbeat → REAL 0.30"]],
    viz: (g, w, h, t) => { for (let k = 0; k < 4; k++) { g.strokeStyle = C.sky; g.globalAlpha = .4 + k * .15; g.beginPath(); for (let x = 0; x <= w; x += 2) { const y = h / 2 - Math.sin((x / w) * 4 * Math.PI * 2 + t * 6 + k * .15) * h * .3; x ? g.lineTo(x, y) : g.moveTo(x, y); } g.stroke(); } g.globalAlpha = 1; } },
  { id: "phys", name: "Measured physics", short: "Skull rigidity, blinks, jitter, light", src: "Our code on the same landmark track · deterministic",
    what: "Fits a rigid 3D motion to bone-anchored landmarks, measures blink rate and speed, frame-to-frame jitter, face-versus-head optical flow, and whether the face is lit together with its surroundings.",
    real: "Small rigid-fit error, 8–21 blinks per minute, smooth motion, face and neck change light together.", fake: "The face warps on its own, blinks are missing or impossibly fast, boundary flicker.",
    weights: [["fake", "2 failed → FAKE 0.50 · 3+ → 0.75"], ["real", "all checks normal → REAL 0.30"]],
    viz: (g, w, h, t) => { const n = 5; for (let i = 0; i < n; i++) { const y = 12 + i * (h - 20) / (n - 1); g.fillStyle = C.muted; g.font = "500 10px JetBrains Mono"; g.fillText(["rigid", "blink", "jitter", "flow", "light"][i], 4, y + 3); const v = .3 + .5 * Math.abs(Math.sin(t * .8 + i)); const bad = i === 0 || i === 2; g.fillStyle = C.line; g.fillRect(60, y - 4, w - 70, 8); g.fillStyle = bad && v > .6 ? C.fake : C.ink; g.fillRect(60, y - 4, (w - 70) * v, 8); } } },
  { id: "reason", name: "Video physics reasoner", short: "Gemini watches the clip", src: "Gemini 3 Flash with native video input · structured JSON",
    what: "Gemini watches the video and lists concrete violations with timestamps: gravity, object permanence, hands and fingers, teeth, hair, reflections, shadows, text, background warping and lip-sync.",
    real: "Nothing found. This counts only a little, because language models miss most modern fakes.", fake: "Specific, timestamped physics or anatomy violations.",
    weights: [["fake", "violations found → FAKE 0.50"], ["real", "nothing found → REAL 0.15"]],
    viz: (g, w, h, t) => { g.fillStyle = C.line; g.fillRect(0, h / 2 - 2, w, 4); const p = (t * .15) % 1; g.fillStyle = C.ink; g.fillRect(0, h / 2 - 2, w * p, 4); [.22, .58, .81].forEach((u, i) => { if (p > u) { g.fillStyle = C.fake; g.beginPath(); g.arc(u * w, h / 2, 6, 0, 7); g.fill(); g.fillStyle = C.ink; g.font = "500 10px JetBrains Mono"; g.fillText(["hand merges", "shadow shifts", "leash slack"][i], u * w - 30, h / 2 - 14 - (i % 2) * 14); } }); } },
  { id: "pixel", name: "Pixel-artifact detector", short: "Vision transformer on sampled frames", src: "Community Forensics ViT (CVPR 2025, 4,803 generators) · local ONNX on CPU",
    what: "Looks for the statistical fingerprints generators leave in pixels, on 16 frames sampled across the clip.",
    real: "No artifacts. Weak evidence, because it misses the newest generators.", fake: "A high AI score across frames.",
    weights: [["fake", "likely AI → FAKE 0.70"], ["real", "no artifacts → REAL 0.20"]],
    viz: (g, w, h, t) => { const n = 16, bw = (w - 8) / n; for (let i = 0; i < n; i++) { const v = .2 + .7 * Math.abs(Math.sin(i * 1.7 + t * .5)); g.fillStyle = v > .6 ? C.fake : "#d4d4d0"; g.fillRect(4 + i * bw + 2, h - 8 - v * (h - 20), bw - 4, v * (h - 20)); } g.strokeStyle = C.ink; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(0, h - 8 - .6 * (h - 20)); g.lineTo(w, h - 8 - .6 * (h - 20)); g.stroke(); g.setLineDash([]); } },
  { id: "path", name: "DINOv2 motion path", short: "How much the video bends in feature space", src: "DINOv2-small · six 2-s clips · after ReStraV (NeurIPS 2025)",
    what: "Embeds each frame with DINOv2 and measures the curvature of the path the video traces through feature space. Real footage tends to move in straighter paths than generated footage.",
    real: "A straighter path.", fake: "A path that bends sharply between frames.",
    weights: [["off", "shown, does not vote: compression and low motion also bend the path"]],
    viz: (g, w, h, t) => { g.strokeStyle = C.ink; g.lineWidth = 1.5; g.beginPath(); for (let i = 0; i <= 40; i++) { const x = 10 + i * (w - 20) / 40; const y = h / 2 + Math.sin(i * .9 + t) * 10 + Math.sin(i * 2.3) * 14; i ? g.lineTo(x, y) : g.moveTo(x, y); } g.stroke(); g.lineWidth = 1; g.strokeStyle = C.sky; g.setLineDash([5, 4]); g.beginPath(); g.moveTo(10, h / 2); g.lineTo(w - 10, h / 2); g.stroke(); g.setLineDash([]); } },
  { id: "prov", name: "Provenance", short: "Metadata and content credentials", src: "ffprobe · C2PA / generator marker scan · under 1 s",
    what: "Reads the file's metadata and looks for C2PA Content Credentials or generator markers. Sora, Adobe Firefly and others sign their output.",
    real: "Never used to say REAL: metadata is easy to strip.", fake: "An AI generator marker in the file is decisive.",
    weights: [["fake", "AI marker → FAKE 1.00"]],
    viz: (g, w, h, t) => { const lines = ["encoder      Lavf61.7.100", "creation     2025-12-20", "c2pa         none", "generator    —"]; g.font = "500 11px JetBrains Mono"; lines.forEach((l, i) => { g.fillStyle = i === Math.floor(t) % 4 ? C.sky : C.muted; g.fillText(l, 10, 22 + i * 24); }); } },
];
let curModel = 0, vizCanvas: HTMLCanvasElement | null = null;
function renderModel(i: number) {
  curModel = i;
  document.querySelectorAll(".db-item").forEach((b, k) => b.classList.toggle("on", k === i));
  const m = MODELS[i];
  const d = $("db-detail");
  d.style.animation = "none"; void d.offsetWidth; d.style.animation = "";
  d.innerHTML = `<h3>${m.name}</h3><div class="src">${m.src}</div><p>${m.what}</p>
    <div class="props"><div class="prop real"><div class="k">Real looks like</div><div class="v">${m.real}</div></div>
    <div class="prop fake"><div class="k">AI looks like</div><div class="v">${m.fake}</div></div></div>
    <div class="weights">${m.weights.map(([c, t]) => `<span class="wchip ${c}">${t}</span>`).join("")}</div>
    <div class="viz"><canvas></canvas></div>`;
  vizCanvas = d.querySelector("canvas");
}
$("db-list").innerHTML = MODELS.map((m, i) => `<button class="db-item" role="tab" data-i="${i}"><span class="ico"><svg viewBox="0 0 24 24">${ICON[m.id]}</svg></span><span><b>${m.name}</b><small>${m.short}</small></span></button>`).join("");
$("db-list").addEventListener("click", (e) => { const b = (e.target as HTMLElement).closest<HTMLElement>(".db-item"); if (b) renderModel(+b.dataset.i!); });
$("db-list").addEventListener("keydown", (e) => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); renderModel((curModel + (e.key === "ArrowDown" ? 1 : MODELS.length - 1)) % MODELS.length); (document.querySelectorAll<HTMLElement>(".db-item")[curModel]).focus(); } });
renderModel(0);

// ---------- debate replay ----------

type Msg = { agent: "pulse" | "newton" | "sherlock"; name: string; round: number; verdict: "FAKE" | "REAL" | "UNSURE"; conf: number; text: string };
const AV = { pulse: "DP", newton: "N", sherlock: "S" };
const DEBATE: Msg[] = [
  { agent: "pulse", name: "Dr. Pulse", round: 1, verdict: "FAKE", conf: 75, text: "Despite the video reasoner's casual confidence, the measured physical anomalies heavily tilt this toward a fabrication [P1, P5]. The biology quality gate failed due to insufficient face visibility [B2], while the skull shape jumps and poor lighting correlation strongly indicate synthetic generation." },
  { agent: "newton", name: "Newton", round: 1, verdict: "FAKE", conf: 82, text: "Colleagues, while the visual reasoner notes natural camera movement [V], the physical telemetry tells a different story. The skull landmarks show non-rigid jumping beyond normal bounds [P1], and the face lighting fails to follow the scene's illumination [P5]." },
  { agent: "pulse", name: "Dr. Pulse", round: 2, verdict: "FAKE", conf: 85, text: "Newton, I agree on the skull landmark instability and the lighting anomalies [P1, P5]. The biology gate failed because the face is too rarely visible [B2], so no pulse can be read. Given these failed checks, we cannot trust the superficial appearance of realism." },
  { agent: "sherlock", name: "Sherlock", round: 2, verdict: "FAKE", conf: 85, text: "I agree with Dr. Pulse and Newton that the quantitative anomalies override surface-level impressions. The skull shape instability [P1] and the lack of lighting correlation with the scene [P5] confirm the synthetic nature of the video." },
  { agent: "newton", name: "Newton", round: 2, verdict: "FAKE", conf: 78, text: "Modern generative models easily mimic handheld camera shake. Skull landmarks jumping in 14.9% of frames [P1] and the complete failure of face lighting to follow the scene [P5] point to a generated video." },
];
let debateRun = 0;
const wait = (ms: number) => new Promise((r) => setTimeout(r, reduced ? 0 : ms));
async function playDebate() {
  const run = ++debateRun;
  const chat = $("chat");
  chat.innerHTML = "";
  $("tally-fake").style.width = "0"; $("tally-v").textContent = "waiting";
  $("chat-round").textContent = "Round 1 · independent";
  let round = 1;
  for (const m of DEBATE) {
    if (run !== debateRun) return;
    if (m.round !== round) {
      round = m.round;
      $("chat-round").textContent = "Round 2 · rebuttals";
      chat.insertAdjacentHTML("beforeend", `<div class="divider">no early stop: Sherlock had no round-1 answer (Gemini quota) · round 2</div>`);
    }
    document.querySelectorAll(".agent").forEach((a) => a.classList.toggle("speaking", (a as HTMLElement).dataset.agent === m.agent));
    const typing = document.createElement("div");
    typing.className = "msg"; typing.dataset.agent = m.agent;
    typing.innerHTML = `<div class="av">${AV[m.agent]}</div><div class="bubble"><span class="typing"><i></i><i></i><i></i></span></div>`;
    chat.appendChild(typing); chat.scrollTop = chat.scrollHeight;
    await wait(900);
    if (run !== debateRun) return;
    typing.innerHTML = `<div class="av">${AV[m.agent]}</div><div class="bubble"><div class="bubble-h"><b>${m.name}</b><span class="vtag ${m.verdict}">${m.verdict}</span><span class="muted">${m.conf}%</span></div><p>${m.text.replace(/\[([^\]]+)\]/g, (_, ids) => ids.split(",").map((s: string) => `<span class="cite">${s.trim()}</span>`).join(""))}</p></div>`;
    chat.scrollTop = chat.scrollHeight;
    await wait(1500);
  }
  document.querySelectorAll(".agent").forEach((a) => a.classList.remove("speaking"));
  $("chat-round").textContent = "Vote · confidence-weighted";
  $("tally-fake").style.width = "100%"; $("tally-v").textContent = "3/3 FAKE";
}
$("chat-replay").addEventListener("click", playDebate);
new IntersectionObserver(([e], o) => { if (e.isIntersecting) { playDebate(); o.disconnect(); } }, { threshold: .35 }).observe($("chat"));

// ---------- vote calculator (mirror of backend/pulseproof/decide.py) ----------

type Opt = { label: string; vote?: [string, number, string] };
const CALC: { key: string; name: string; note: string; opts: Opt[]; def: number }[] = [
  { key: "prov", name: "Provenance", note: "file metadata", def: 0, opts: [{ label: "Nothing" }, { label: "AI marker", vote: ["FAKE", 1.0, "AI marker in the file"] }] },
  { key: "pix", name: "Pixel artifacts", note: "ViT on 16 frames", def: 1, opts: [{ label: "AI", vote: ["FAKE", .7, "AI score high"] }, { label: "Unsure" }, { label: "Clean", vote: ["REAL", .2, "no artifacts"] }] },
  { key: "phys", name: "Measured physics", note: "checks failed", def: 1, opts: [{ label: "0", vote: ["REAL", .3, "all checks normal"] }, { label: "1" }, { label: "2", vote: ["FAKE", .5, "2 checks failed"] }, { label: "3+", vote: ["FAKE", .75, "3 checks failed"] }] },
  { key: "bio", name: "Biology", note: "heartbeat", def: 1, opts: [{ label: "None", vote: ["FAKE", .45, "no heartbeat, good face"] }, { label: "Unclear" }, { label: "Found", vote: ["REAL", .3, "consistent heartbeat"] }] },
  { key: "rsn", name: "Video reasoner", note: "Gemini", def: 2, opts: [{ label: "Violations", vote: ["FAKE", .5, "physics violations"] }, { label: "Unclear" }, { label: "Nothing", vote: ["REAL", .15, "saw nothing wrong"] }] },
];
const calcState: Record<string, number> = Object.fromEntries(CALC.map((c) => [c.key, c.def]));
$("calc-inputs").innerHTML = CALC.map((c) => `<div class="ci"><div><b>${c.name}</b><small>${c.note}</small></div><div class="seg" data-key="${c.key}">${c.opts.map((o, i) => `<button data-i="${i}" data-v="${o.vote?.[0] ?? ""}" class="${i === c.def ? "on" : ""}">${o.label}</button>`).join("")}</div></div>`).join("")
  + `<div class="ci"><div><b>DINOv2 motion path</b><small>shown on the site, no vote yet</small></div><span class="wchip off">not voting</span></div>`;
$("calc-inputs").addEventListener("click", (e) => {
  const b = (e.target as HTMLElement).closest("button"); const seg = b?.closest<HTMLElement>(".seg");
  if (!b || !seg) return;
  calcState[seg.dataset.key!] = +b.dataset.i!;
  seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  calc();
});
$("panel").addEventListener("input", calc);
function calc() {
  const votes = CALC.map((c) => c.opts[calcState[c.key]].vote).filter(Boolean) as [string, number, string][];
  const W = votes.reduce((s, v) => s + v[1], 0);
  const ms = W ? votes.reduce((s, v) => s + v[1] * (v[0] === "REAL" ? 1 : -1), 0) / W : 0;
  const ag = +($<HTMLInputElement>("panel").value);
  const share = votes.length ? .6 : 0;
  const final = share * ms + (1 - share) * ag;
  let verdict = final >= .25 ? "REAL" : final <= -.25 ? "FAKE" : "INCONCLUSIVE";
  const realSupport = votes.filter((v) => v[0] === "REAL").reduce((s, v) => s + v[1], 0);
  const gated = verdict === "REAL" && realSupport < .4;
  if (gated) verdict = "INCONCLUSIVE";
  $("panel-v").textContent = (ag >= 0 ? "+" : "") + ag.toFixed(2);
  $("needle").style.left = `${((final + 1) / 2) * 100}%`;
  const v = $("calc-verdict"); v.textContent = verdict; v.className = `calc-verdict ${verdict}`;
  const sgn = (x: number) => (x >= 0 ? "+" : "−") + Math.abs(x).toFixed(2);
  $("calc-math").innerHTML = (votes.length ? votes.map((x) => `${x[0] === "FAKE" ? "−" : "+"}${x[1].toFixed(2)} ${x[2]}`).join("<br>") : "no measurement votes → panel decides alone")
    + `<br>measurements <b>${sgn(ms)}</b> × ${share} + panel <b>${sgn(ag)}</b> × ${(1 - share).toFixed(1)} = <b>${sgn(final)}</b>`;
  const gate = $("calc-gate");
  gate.hidden = !gated;
  gate.textContent = gated ? `Real-needs-proof gate: score says REAL, but measurements give only ${realSupport.toFixed(2)} of positive support (needs 0.40). Verdict held at INCONCLUSIVE.` : "";
}
calc();

// ---------- extension phone feed ----------

const feed = $("feed");
const inner = document.createElement("div");
inner.className = "feed-inner";
inner.append(...[...feed.children]);
feed.appendChild(inner);
const posts = [...inner.querySelectorAll<HTMLElement>(".post")];
let feedIdx = 0, feedOn = false;
async function feedLoop() {
  while (feedOn) {
    const p = posts[feedIdx];
    p.classList.remove("done"); p.classList.add("scan");
    await wait(2200);
    p.classList.remove("scan"); p.classList.add("done");
    await wait(2300);
    feedIdx = (feedIdx + 1) % posts.length;
    if (feedIdx === 0) { inner.style.transition = "none"; posts.forEach((x) => x.classList.remove("done", "scan")); }
    inner.style.transform = `translateY(${-feedIdx * 576}px)`;
    if (feedIdx === 0) { void inner.offsetWidth; inner.style.transition = ""; }
    await wait(900);
  }
}
new IntersectionObserver(([e]) => { const was = feedOn; feedOn = e.isIntersecting; if (feedOn && !was) feedLoop(); }, { threshold: .3 }).observe(feed);

// ---------- results ----------

const RESULTS: { name: string; note: string; truth: string; verdict: "FAKE" | "REAL" | "INCONCLUSIVE"; votes: [string, string, number][]; time: string }[] = [
  { name: "Dog video", note: "newest-generation AI, from X", truth: "AI", verdict: "FAKE", votes: [["Measured physics", "FAKE", .75], ["Video reasoner", "REAL", .15]], time: "85 s" },
  { name: "NVIDIA AI sample", note: "generated flood clip", truth: "AI", verdict: "FAKE", votes: [["Pixel artifacts", "FAKE", .7]], time: "67 s" },
  { name: "Animated still photo", note: "one photo, made to move", truth: "Fake", verdict: "FAKE", votes: [["Measured physics", "FAKE", .75], ["Biology", "FAKE", .45], ["Video reasoner", "FAKE", .5]], time: "63 s" },
  { name: "Handstand reel (Instagram, labelled AI)", note: "no face; pixel artifacts in 10/16 frames", truth: "AI", verdict: "FAKE", votes: [["Pixel artifacts", "FAKE", .7], ["Video reasoner", "REAL", .15]], time: "12 s" },
  { name: "Film fan edit (2004 movie)", note: "17 cuts, captions, re-encoded", truth: "Real", verdict: "REAL", votes: [["Measured physics", "REAL", .3], ["Pixel artifacts", "REAL", .2], ["Video reasoner", "REAL", .15]], time: "16 s" },
  { name: "Second AI clip from X", note: "talking head; missed", truth: "AI", verdict: "INCONCLUSIVE", votes: [["Biology", "FAKE", .45], ["Measured physics", "REAL", .3], ["Pixel artifacts", "REAL", .2]], time: "70 s" },
  { name: "Edited Instagram reel", note: "12 cuts, zooms, pasted images", truth: "Real", verdict: "REAL", votes: [["Measured physics", "REAL", .3], ["Video reasoner", "REAL", .15]], time: "61 s" },
  { name: "Real interview 1", note: "Wikimedia Commons", truth: "Real", verdict: "REAL", votes: [["Measured physics", "REAL", .3], ["Video reasoner", "REAL", .15]], time: "53 s" },
  { name: "Real interview 2", note: "Wikimedia Commons", truth: "Real", verdict: "REAL", votes: [["Pixel artifacts", "REAL", .2], ["Measured physics", "REAL", .3], ["Biology", "REAL", .3], ["Video reasoner", "REAL", .15]], time: "56 s" },
  { name: "NVIDIA real sample", note: "real footage, no face measurements", truth: "Real", verdict: "INCONCLUSIVE", votes: [["Pixel artifacts", "REAL", .2], ["Video reasoner", "REAL", .15]], time: "38 s" },
];
$("results-rows").innerHTML = RESULTS.map((r) => `<div class="tr"><span class="t-name"><b>${r.name}</b><small>${r.note}</small></span><span>${r.truth}</span>
  <span><span class="stamp ${r.verdict === "FAKE" ? "fake" : r.verdict === "REAL" ? "real" : "unsure"}">${r.verdict}</span></span>
  <span class="vchips">${r.votes.map(([s, v, w]) => `<span class="wchip ${v === "FAKE" ? "fake" : "real"}">${s} ${v === "FAKE" ? "−" : "+"}${w.toFixed(2)}</span>`).join("")}</span>
  <span class="t-time">${r.time}</span></div>`).join("");

// ---------- CTA heartbeat line ----------

const cta = $<HTMLCanvasElement>("cta-wave");
function ecg(u: number) {
  const x = u % 1;
  if (x < .42) return 0;
  if (x < .46) return -(x - .42) * 4;
  if (x < .49) return (x - .46) * 30 - .16;
  if (x < .53) return .74 - (x - .49) * 34;
  if (x < .56) return -.62 + (x - .53) * 20;
  if (x < .7) return Math.sin(((x - .56) / .14) * Math.PI) * .12;
  return 0;
}
function drawCta(t: number) {
  const { g, w, h } = fitCanvas(cta);
  g.clearRect(0, 0, w, h);
  const y0 = h * .88;
  g.strokeStyle = "rgba(255,255,255,.06)"; g.lineWidth = 1;
  for (let x = 0; x < w; x += 40) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, h); g.stroke(); }
  for (let y = 0; y < h; y += 40) { g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); }
  const head = (t * .22) % 1.2;
  g.lineWidth = 2;
  for (let x = 0; x <= w; x += 2) {
    const u = x / w;
    const age = head - u;
    if (age < 0 || age > .9) continue;
    g.strokeStyle = `rgba(56,189,248,${(1 - age / .9) * .85})`;
    g.beginPath();
    g.moveTo(x, y0 - ecg(u * 3) * h * .22);
    g.lineTo(x + 2, y0 - ecg((x + 2) / w * 3) * h * .22);
    g.stroke();
  }
}

// ---------- animation loop (only draws what is on screen) ----------

const visible = new Set<Element>();
const visIO = new IntersectionObserver((es) => es.forEach((e) => (e.isIntersecting ? visible.add(e.target) : visible.delete(e.target))));
[face, waves, cta, $("db-detail")].forEach((el) => visIO.observe(el));
const t0 = performance.now();
function frame(now: number) {
  const t = (now - t0) / 1000;
  if (visible.has(face)) { drawFace(t); updateMetrics(t); }
  if (visible.has(waves)) drawWaves(t);
  if (visible.has(cta)) drawCta(t);
  if (vizCanvas && visible.has($("db-detail"))) { const { g, w, h } = fitCanvas(vizCanvas); g.clearRect(0, 0, w, h); MODELS[curModel].viz(g, w, h, t); }
  requestAnimationFrame(frame);
}
if (reduced) { drawFace(1); drawWaves(1); updateMetrics(1); drawCta(3); } else requestAnimationFrame(frame);

export {};
