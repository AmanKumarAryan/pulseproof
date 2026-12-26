// PulseProof web client: upload, then render the event stream from the API.

type Ev = Record<string, any> & { type: string };

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const esc = (v: unknown) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
const fmtMs = (ms: number) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`);

const AVATAR: Record<string, string> = { pulse: "DP", newton: "N", sherlock: "S" };
const ICON: Record<string, string> = {
  biology: '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
  physics: '<circle cx="12" cy="12" r="8"/><path d="M12 4v16M4 12h16"/>',
  reasoner: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9l5 3-5 3z"/>',
  visual: '<rect x="4" y="4" width="7" height="7"/><rect x="13" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/>',
  temporal: '<path d="M4 18c4-10 8 4 16-12"/><circle cx="4" cy="18" r="1.5"/><circle cx="20" cy="6" r="1.5"/>',
  provenance: '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h5"/>',
};
const STAGES: [string, string][] = [
  ["upload", "Upload"],
  ["provenance", "Provenance scan"],
  ["biology", "Biology model (face tracking + pulse)"],
  ["physics", "Measured physics checks"],
  ["reasoner", "Video physics reasoner"],
  ["visual", "Pixel-artifact detector"],
  ["temporal", "DINOv2 motion path"],
  ["debate", "Agent debate"],
  ["verdict", "Vote"],
];

let evidence: Map<string, string> = new Map();
let source: EventSource | null = null;
let startedAt = 0;
let timer = 0;
const stageState: Record<string, { state: "wait" | "run" | "ok" | "err"; ms?: number; t0?: number }> = {};

// ---------- status ----------

async function loadStatus() {
  try {
    const h = await (await fetch("/api/health")).json();
    $("status").innerHTML = [
      `<span class="chip ${h.gemini ? "on" : "off"}">Gemini</span>`,
      `<span class="chip ${h.nvidia ? "on" : "off"}">NVIDIA</span>`,
    ].join("");
  } catch {
    $("status").innerHTML = `<span class="chip off">API offline</span>`;
  }
}

// ---------- upload ----------

function pick(file: File) {
  if (!file.type.startsWith("video/") && !/\.(mp4|mov|m4v|webm|mkv|avi)$/i.test(file.name)) {
    alert("Please choose a video file.");
    return;
  }
  reset();
  $("hero").hidden = true;
  $("app").hidden = false;
  const v = $<HTMLVideoElement>("video");
  v.src = URL.createObjectURL(file);
  upload(file);
}

async function upload(file: File) {
  setStage("upload", "run");
  const fd = new FormData();
  fd.append("file", file);
  try {
    const r = await fetch("/api/analyze", { method: "POST", body: fd });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `HTTP ${r.status}`);
    const { job_id } = await r.json();
    setStage("upload", "ok");
    ["provenance", "biology", "physics", "reasoner", "visual", "temporal"].forEach((s) => setStage(s, "run"));
    listen(job_id);
  } catch (e) {
    setStage("upload", "err");
    setVerdict("inconclusive", "Upload failed", String((e as Error).message));
  }
}

function listen(jobId: string) {
  source?.close();
  source = new EventSource(`/api/jobs/${jobId}/events`);
  source.onmessage = (m) => handle(JSON.parse(m.data));
  source.onerror = () => { /* EventSource retries by itself; the server replays from the start */ };
}

// ---------- stages ----------

function renderStages() {
  $("stages").innerHTML = STAGES.map(([id, label]) => {
    const s = stageState[id] ?? { state: "wait" };
    const t = s.ms !== undefined ? fmtMs(s.ms) : s.state === "run" && s.t0 ? fmtMs(performance.now() - s.t0) : "";
    return `<li class="${s.state}"><span class="ic"></span><span class="name">${label}</span><span class="t">${t}</span></li>`;
  }).join("");
}

function setStage(id: string, state: "run" | "ok" | "err", ms?: number) {
  const prev = stageState[id];
  stageState[id] = { state, ms: ms ?? (state === "ok" && prev?.t0 ? Math.round(performance.now() - prev.t0) : undefined), t0: state === "run" ? performance.now() : prev?.t0 };
  renderStages();
}

// ---------- event handling ----------

function handle(ev: Ev) {
  switch (ev.type) {
    case "report":
      setStage(ev.kind, "ok", ev.ms);
      ({ biology: renderBiology, physics: renderPhysics, reasoner: renderReasoner, provenance: renderProvenance, visual: renderVisual, temporal: renderTemporal } as Record<string, (d: any) => void>)[ev.kind]?.(ev.data);
      break;
    case "stage":
      if (ev.stage === "debate") setStage("debate", "run");
      break;
    case "panel":
      renderPanel(ev);
      break;
    case "round":
      $("chat").insertAdjacentHTML("beforeend", `<div class="round-sep">Round ${ev.round}${ev.round === 1 ? " · independent opinions" : " · rebuttals"}</div>`);
      break;
    case "agent_thinking":
      $("chat").insertAdjacentHTML("beforeend", `<div class="msg" id="typing-${ev.agent}-${ev.round}"><div class="avatar av-${ev.agent}">${AVATAR[ev.agent] ?? "AI"}</div><div class="typing">${esc(agentName(ev.agent))} is thinking</div></div>`);
      break;
    case "agent_message":
      renderMessage(ev);
      break;
    case "measurement_vote":
      $("chat").insertAdjacentHTML("beforeend", `<div class="note"><b>Measurement vote</b> (60% of the verdict, no AI): ${
        (ev.votes ?? []).map((v: any) => `${esc(v.source)} → ${esc(v.verdict)} ×${v.weight}`).join(" · ") || "no usable measurements"}</div>`);
      break;
    case "queued":
      $("v-sub").textContent = ev.message;
      break;
    case "early_stop":
      $("chat").insertAdjacentHTML("beforeend", `<div class="note">Early stop: ${esc(ev.reason)}</div>`);
      break;
    case "verdict":
      setStage("debate", "ok", ev.timings?.debate);
      setStage("verdict", "ok", ev.timings?.total);
      renderVerdict(ev);
      break;
    case "error":
      setVerdict("inconclusive", "Error", ev.message);
      Object.entries(stageState).forEach(([k, s]) => s.state === "run" && setStage(k, "err"));
      break;
    case "done":
      source?.close();
      clearInterval(timer);
      break;
  }
}

// ---------- model cards ----------

function card(id: string, title: string, pill: string, pillClass: string, model: string, body: string) {
  $(`card-${id}`).innerHTML = `<h3><span><span class="ico"><svg viewBox="0 0 24 24">${ICON[id] ?? ""}</svg></span>${title}</span><span class="pill ${pillClass}">${esc(pill)}</span></h3><div class="model">${esc(model)}</div><div class="body">${body}</div>`;
}

function renderBiology(d: any) {
  const map: Record<string, [string, string]> = { real_pulse: ["REAL PULSE", "real"], no_pulse: ["NO PULSE", "fake"], inconclusive: ["CAN'T TELL", "unsure"] };
  const [pill, cls] = map[d.verdict] ?? ["?", "na"];
  const feats = Object.values(d.features ?? {}) as any[];
  const maxC = Math.max(0.5, ...feats.map((f) => Math.abs(f.contribution)));
  const featHtml = feats.map((f) => {
    const w = (Math.abs(f.contribution) / maxC) * 50;
    const pos = f.contribution >= 0;
    return `<div class="feat" title="${esc(f.help)}"><span class="lbl">${esc(f.label)}</span><span class="val">${f.value ?? "–"}</span>
      <div class="bar"><i style="left:${pos ? 50 : 50 - w}%;width:${w}%;background:${pos ? "var(--real)" : "var(--fake)"}"></i></div></div>`;
  }).join("");
  const q = d.quality ?? {};
  const mapImg = typeof d.pulse_map === "string" && d.pulse_map.startsWith("data:image/png;base64,") ? `<img class="pulse-map" src="${d.pulse_map}" alt="Pulse map" />
    <div class="small">Pulse map: green = strong heartbeat in that patch, red = none. White ticks show timing; real faces point the same way.</div>` : "";
  card("biology", "Biology model", pill, cls, d.model, `
    <div><span class="bignum">${d.heart_rate_bpm ? Math.round(d.heart_rate_bpm) + " bpm" : "–"}</span>
      <span class="muted"> · real-pulse score ${d.p_real ?? "–"}</span></div>
    <div>${esc(d.summary)}</div>
    ${q.ok === false ? `<div class="note warn">Quality gate: ${esc((q.reasons ?? []).join("; "))}</div>` : ""}
    ${mapImg}
    ${d.waveform?.length ? `<canvas class="wave" id="wave"></canvas><div class="small">Fused pulse wave from all skin patches</div>` : ""}
    <div class="small">Evidence (bar = push toward real → green, toward fake → red)</div>${featHtml}
    <div class="small">Face ${q.face_px ?? "?"} px · ${q.fps ?? "?"} fps · ${q.duration_s ?? "?"} s · blockiness ${q.blockiness ?? "?"} · ${d.windows ?? 0} windows</div>`);
  if (d.waveform?.length) drawWave($<HTMLCanvasElement>("wave"), d.waveform);
}

function drawWave(c: HTMLCanvasElement, y: number[]) {
  const dpr = devicePixelRatio || 1;
  c.width = c.clientWidth * dpr; c.height = c.clientHeight * dpr;
  const ctx = c.getContext("2d")!;
  ctx.scale(dpr, dpr);
  const W = c.clientWidth, H = c.clientHeight;
  const lo = Math.min(...y), hi = Math.max(...y);
  ctx.strokeStyle = "#0ea5e9"; ctx.lineWidth = 1.6; ctx.beginPath();
  y.forEach((v, i) => { const X = (i / (y.length - 1)) * W, Y = H - 4 - ((v - lo) / (hi - lo || 1)) * (H - 8); i ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); });
  ctx.stroke();
}

function renderPhysics(d: any) {
  const sus = d.suspicious ?? 0;
  card("physics", "Measured physics", sus ? `${sus} ISSUE${sus > 1 ? "S" : ""}` : "NORMAL", sus ? "fake" : "real", d.model, `
    <div>${esc(d.summary)}</div>
    ${(d.checks ?? []).map((c: any) => `<div class="check"><span class="st st-${esc(c.status === "n/a" ? "na" : c.status)}"></span><b>${esc(c.label)}</b><span class="d">${esc(c.detail)}</span></div>`).join("")}`);
}

function tsToSec(t: string): number {
  const m = /^(\d+):(\d{1,2}(?:\.\d+)?)$/.exec(String(t).trim());
  return m ? Number(m[1]) * 60 + Number(m[2]) : Number(t) || 0;
}

function renderReasoner(d: any) {
  if (!d.available) {
    card("reasoner", "Video physics reasoner", "OFFLINE", "na", d.model, `<div class="muted">${esc(d.summary)}</div>`);
    return;
  }
  const map: Record<string, [string, string]> = { likely_real: ["LIKELY REAL", "real"], likely_ai: ["LIKELY AI", "fake"], unclear: ["UNCLEAR", "unsure"] };
  const [pill, cls] = map[d.overall] ?? ["?", "na"];
  const v = (d.violations ?? []) as any[];
  card("reasoner", "Video physics reasoner", pill, cls, `${d.model} · ${d.confidence ?? "?"}% confident`, `
    <div>${esc(d.summary)}</div>
    ${v.length ? `<div class="small">Violations (click a time to jump there)</div><ul class="plain">${v.map((x) =>
      `<li><span class="ts" data-t="${tsToSec(x.t)}">${esc(x.t)}</span> <span class="sev-${esc(String(x.severity).toLowerCase())}">[${esc(x.severity)}]</span> <b>${esc(x.category)}</b>: ${esc(x.what)}</li>`).join("")}</ul>`
      : `<div class="muted">No physics violations reported.</div>`}
    ${d.natural_signs?.length ? `<div class="small">Signs of a real recording</div><ul class="plain">${d.natural_signs.map((s: string) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}
    ${d.thinking ? `<details><summary>Model's reasoning</summary><div class="thinking">${esc(d.thinking)}</div></details>` : ""}`);
}

function renderVisual(d: any) {
  if (!d.available) {
    card("visual", "Pixel-artifact detector", "OFFLINE", "na", d.model, `<div class="muted">${esc(d.summary)}</div>`);
    return;
  }
  const map: Record<string, [string, string]> = { likely_real: ["NO ARTIFACTS", "real"], likely_ai: ["AI ARTIFACTS", "fake"], unclear: ["UNCLEAR", "unsure"] };
  const [pill, cls] = map[d.verdict] ?? ["?", "na"];
  const frames = (d.per_frame ?? []) as any[];
  const bars = frames.map((f) => `<span class="ts fbar" data-t="${f.t}" title="${f.t}s: ${Math.round(f.p_fake * 100)}% AI"><i style="height:${Math.max(4, f.p_fake * 100)}%;background:${f.p_fake > 0.5 ? "var(--fake)" : "var(--real)"}"></i></span>`).join("");
  card("visual", "Pixel-artifact detector", pill, cls, d.model, `
    <div><span class="bignum">${Math.round((d.p_fake ?? 0) * 100)}%</span><span class="muted"> AI score · ${esc(d.frames_flagged)} frames flagged</span></div>
    <div class="fbars">${bars}</div><div class="small">AI probability per sampled frame (click to jump)</div>
    <div class="small">${esc(d.summary)}</div>`);
}

function renderTemporal(d: any) {
  if (!d.available) {
    card("temporal", "DINOv2 motion path", "OFFLINE", "na", d.model, `<div class="muted">${esc(d.summary)}</div>`);
    return;
  }
  const map: Record<string, [string, string]> = { likely_real: ["STRAIGHT", "real"], likely_ai: ["BENT PATH", "fake"], unclear: ["UNCLEAR", "unsure"] };
  const [pill, cls] = map[d.verdict] ?? ["?", "na"];
  const lo = 85, hi = 115;
  const pct = (v: number) => Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100));
  const bars = (d.per_clip ?? []).map((c: any) => `<span class="ts fbar" data-t="${c.t}" title="${c.t}s: ${c.curv_mean.toFixed(1)}°"><i style="height:${Math.max(4, pct(c.curv_mean))}%;background:${c.curv_mean >= d.thresholds.ai_min ? "var(--fake)" : c.curv_mean <= d.thresholds.real_max ? "var(--real)" : "var(--unsure)"}"></i></span>`).join("");
  card("temporal", "DINOv2 motion path", pill, cls, d.model, `
    <div><span class="bignum">${d.curvature}°</span><span class="muted"> median bend · ${esc(d.clips_bent)} clips above ${d.thresholds.ai_min}°</span></div>
    <div class="fbars thr" style="--thr:${100 - pct(d.thresholds.ai_min)}%">${bars}</div>
    <div class="small">Bend per 2-second clip (click to jump). Dashed line = AI threshold. Real video moves along a straighter path through DINOv2's feature space; generated video bends more.</div>
    <div class="note warn">Experimental, not voting: compression and low motion also bend the path. It votes again once calibrated on real social-media video.</div>`);
}

function renderProvenance(d: any) {
  card("provenance", "Provenance", d.ai_marker ? "AI MARKER" : "NO MARKER", d.ai_marker ? "fake" : "na", d.model, `
    <div>${esc(d.summary)}</div>
    <div class="small">${esc([d.container, d.codec, d.resolution, d.fps && `${d.fps} fps`, d.duration_s && `${d.duration_s} s`].filter(Boolean).join(" · "))}</div>
    ${d.encoder || d.software ? `<div class="small">Encoder: ${esc(d.encoder ?? "–")} · Software: ${esc(d.software ?? "–")}</div>` : ""}
    ${d.findings?.length ? `<ul class="plain">${d.findings.map((f: string) => `<li>${esc(f)}</li>`).join("")}</ul>` : ""}`);
}

// ---------- debate ----------

let agents: any[] = [];
const agentName = (id: string) => agents.find((a) => a.id === id)?.name ?? id;

function renderPanel(ev: Ev) {
  agents = ev.agents;
  evidence = new Map(String(ev.evidence_table).split("\n").map((l) => { const i = l.indexOf(" | "); return [l.slice(0, i).trim(), l.slice(i + 3)]; }));
  $("evidence-table").textContent = ev.evidence_table;
  $("panel").innerHTML = agents.map((a) => `<div class="agent-card"><div class="avatar av-${a.id}">${AVATAR[a.id] ?? "AI"}</div>
    <div><b>${esc(a.name)}</b> · ${esc(a.role)}<div class="small">${esc(a.model)}${a.sees_video ? " · watches the video" : ""}</div></div></div>`).join("");
  $("chat").innerHTML = "";
}

function verdictPill(v: string | null) {
  if (!v) return `<span class="pill na">ERROR</span>`;
  const cls = v === "REAL" ? "real" : v === "FAKE" ? "fake" : "unsure";
  return `<span class="pill ${cls}">${esc(v)}</span>`;
}

function renderMessage(m: Ev) {
  document.getElementById(`typing-${m.agent}-${m.round}`)?.remove();
  const cites = [
    ...(m.evidence ?? []).map((e: any) => `<span class="cite" title="${esc(e.id === "V" ? "Own observation from watching the video" : evidence.get(e.id) ?? "")}">${esc(e.id)}: ${esc(e.point)}</span>`),
    ...(m.dropped_citations ?? []).map((e: any) => `<span class="cite bad" title="This ID is not in the evidence table, so the claim was ignored">${esc(e.id)}: ${esc(e.point)}</span>`),
  ].join("");
  const body = m.verdict
    ? `<div class="arg">${esc(m.argument)}</div>${cites ? `<div class="cites">${cites}</div>` : ""}
       ${m.thinking ? `<details><summary>Show ${esc(m.name)}'s private reasoning</summary><div class="thinking">${esc(m.thinking)}</div></details>` : ""}`
    : `<div class="arg err">Couldn't answer: ${esc(m.error)}</div>`;
  $("chat").insertAdjacentHTML("beforeend", `<div class="msg"><div class="avatar av-${m.agent}">${AVATAR[m.agent] ?? "AI"}</div>
    <div class="bubble"><div class="who"><b>${esc(m.name)}</b>${verdictPill(m.verdict)}${m.verdict ? `<span>${m.confidence}% confident</span>` : ""}
      <span class="meta">${esc(m.model)}${m.sees_video ? " · video" : ""}${m.ms ? ` · ${fmtMs(m.ms)}` : ""}</span></div>${body}</div></div>`);
}

// ---------- verdict ----------

function setVerdict(cls: string, main: string, sub: string) {
  $("verdict").className = `verdict ${cls}`;
  $("v-main").textContent = main;
  $("v-sub").textContent = sub;
}

function renderVerdict(ev: Ev) {
  const label: Record<string, [string, string]> = { REAL: ["real", "Real person"], FAKE: ["fake", "Likely AI / deepfake"], INCONCLUSIVE: ["inconclusive", "Inconclusive"] };
  const [cls, main] = label[ev.verdict] ?? ["inconclusive", ev.verdict];
  if (ev.gated) $("chat").insertAdjacentHTML("beforeend", `<div class="note stop"><b>${ev.overruled ? "Measurements overrule the panel:" : "Real-needs-proof gate:"}</b> ${esc(ev.gate_reason)}</div>`);
  setVerdict(cls, main, `Confidence ${ev.confidence}% · ${ev.rounds} round${ev.rounds === 1 ? "" : "s"} · ${fmtMs(ev.timings?.total ?? 0)} total`);
  const col = (v: string) => (v === "REAL" ? "var(--real)" : v === "FAKE" ? "var(--fake)" : "var(--unsure)");
  const m = ev.measurement ?? { votes: [], share: 0, score: 0 };
  const p = ev.panel ?? { votes: [], share: 1, score: 0 };
  const half = (s: number) => `${Math.round(s * 100)}%`;
  $("votes").innerHTML = `
    <div class="small">Measurements · ${half(m.share)} of verdict · score ${m.score >= 0 ? "+" : ""}${m.score.toFixed(2)}</div>
    ${(m.votes ?? []).map((v: any) => `<div class="vote" title="${esc(v.reason)}"><span>${esc(v.source)}</span><div class="bar"><i style="width:${v.weight * 100}%;background:${col(v.verdict)}"></i></div><span>${esc(v.verdict)} ×${v.weight}</span></div>`).join("")}
    <div class="small">Agent panel · ${half(p.share)} of verdict · score ${p.score >= 0 ? "+" : ""}${p.score.toFixed(2)}</div>
    ${(p.votes ?? []).map((v: any) => `<div class="vote"><span>${esc(v.name)}</span><div class="bar"><i style="width:${v.confidence}%;background:${col(v.verdict)}"></i></div><span>${esc(v.verdict)} ${v.confidence}%</span></div>`).join("")}`;
}

// ---------- wiring ----------

function reset() {
  source?.close();
  Object.keys(stageState).forEach((k) => delete stageState[k]);
  renderStages();
  setVerdict("pending", "Analysing…", "Models are running");
  $("votes").innerHTML = "";
  ["biology", "physics", "reasoner", "visual", "temporal", "provenance"].forEach((id) => { $(`card-${id}`).querySelector(".body")!.innerHTML = `<span class="muted">Waiting…</span>`; });
  $("panel").innerHTML = "";
  $("chat").innerHTML = `<p class="muted">The panel starts once all model reports are in.</p>`;
  $("evidence-table").textContent = "";
  startedAt = performance.now();
  clearInterval(timer);
  timer = window.setInterval(() => { if (performance.now() - startedAt < 600000) renderStages(); }, 200);
}

const drop = $("drop");
$<HTMLInputElement>("file").addEventListener("change", (e) => { const f = (e.target as HTMLInputElement).files?.[0]; if (f) pick(f); });
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); const f = e.dataTransfer?.files?.[0]; if (f) pick(f); });
$("new").addEventListener("click", () => { source?.close(); $("app").hidden = true; $("hero").hidden = false; $<HTMLInputElement>("file").value = ""; });
document.addEventListener("click", (e) => {
  const t = (e.target as HTMLElement).closest(".ts") as HTMLElement | null;
  if (t) { const v = $<HTMLVideoElement>("video"); v.currentTime = Number(t.dataset.t) || 0; v.play(); }
});
loadStatus();
renderStages();

export {};
