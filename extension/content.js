// PulseProof content script: records ~10 s of the video you're watching (straight from the <video>
// element, no download), sends it to the PulseProof server, and draws the verdict on top of the video.
(() => {
  if (window.__pulseproof) return;
  window.__pulseproof = true;

  const RECORD_MS = 10000;        // bio model needs an 8-s window; 10 s gives two
  const MIN_SIDE_PX = 160;        // ignore thumbnails and avatars
  const VISIBLE = 0.6;
  const MAX_PENDING = 2;          // clips waiting on the server while we record the next one (debate takes ~30-45 s)

  const host = location.hostname;
  const platform = /youtube/.test(host) ? "youtube" : /instagram/.test(host) ? "instagram" : /(^|\.)x\.com$|twitter/.test(host) ? "x" : "web";

  let settings = { enabled: true, showReal: true };
  chrome.storage.sync.get(settings, (s) => (settings = { ...settings, ...s }));
  chrome.storage.onChanged.addListener((ch) => {
    for (const k of Object.keys(ch)) settings[k] = ch[k].newValue;
  });

  // ---------- overlay ----------
  const root = document.createElement("div");
  root.id = "pp-root";
  document.documentElement.appendChild(root);

  /** @type {Map<HTMLVideoElement, any>} */
  const states = new Map();
  const results = new Map(); // key -> result, so scrolling back doesn't rescan
  const visibility = new WeakMap();
  let recording = false;
  let pending = 0;

  const io = new IntersectionObserver((entries) => {
    for (const e of entries) visibility.set(e.target, e.intersectionRatio);
  }, { threshold: [0, 0.3, 0.6, 0.9] });

  function track(v) {
    if (states.has(v)) return;
    const box = document.createElement("div");
    box.className = "pp-box";
    box.style.display = "none";
    root.appendChild(box);
    states.set(v, { v, box, status: "idle", key: null, result: null, openDetails: false, progress: 0 });
    io.observe(v);
  }

  function place(st) {
    const r = st.v.getBoundingClientRect();
    const vis = visibility.get(st.v) || 0;
    const hidden = st.status === "done" && st.result?.verdict === "REAL" && !settings.showReal;
    if (!settings.enabled || hidden || st.status === "idle" || vis < 0.05 || r.width < MIN_SIDE_PX || r.height < MIN_SIDE_PX) {
      st.box.style.display = "none";
      return;
    }
    st.box.style.display = "block";
    st.box.style.left = `${r.left}px`;
    st.box.style.top = `${r.top}px`;
    st.box.style.width = `${r.width}px`;
    st.box.style.height = `${r.height}px`;
  }

  function frame() {
    for (const [v, st] of states) {
      if (!v.isConnected) { st.box.remove(); io.unobserve(v); states.delete(v); continue; }
      place(st);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  function render(st) {
    const r = st.result;
    st.box.className = "pp-box";
    st.box.textContent = "";
    const tag = document.createElement("div");
    tag.className = "pp-tag";
    if (st.status === "recording") {
      tag.innerHTML = `<span class="pp-spin"></span><span>PulseProof · watching ${Math.min(10, Math.round(st.progress / 1000))}/10 s</span>`;
    } else if (st.status === "analysing") {
      tag.innerHTML = `<span class="pp-spin"></span><span>PulseProof · models + agent debate… ${Math.round((performance.now() - (st.sentAt || performance.now())) / 1000)} s</span>`;
    } else if (st.status === "blocked") {
      tag.textContent = "PulseProof · this player blocks reading the video";
      fadeLater(st, tag);
    } else if (st.status === "error") {
      tag.textContent = `PulseProof · ${st.error || "API offline"}`;
      fadeLater(st, tag);
    } else if (r) {
      const pct = `${r.p_ai}%`;
      if (r.verdict === "FAKE") {
        st.box.classList.add("pp-fake");
        tag.innerHTML = `<span>⚠ Likely AI-generated</span><span>${esc(pct)} · details ▾</span>`;
      } else if (r.verdict === "POSSIBLY_AI" || (r.verdict === "INCONCLUSIVE" && r.score <= -0.1)) {
        st.box.classList.add("pp-maybe");
        tag.innerHTML = `<span>⚠ Possibly AI · details ▾</span>`;
      } else if (r.verdict === "REAL") {
        st.box.classList.add("pp-real");
        tag.innerHTML = `<span>✓ No AI signs</span>`;
        fadeLater(st, tag);
      } else {
        tag.innerHTML = `<span>? PulseProof can't tell</span>`;
        fadeLater(st, tag);
      }
    }
    tag.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      st.openDetails = !st.openDetails;
      render(st);
    });
    st.box.appendChild(tag);
    if (r && st.openDetails) st.box.appendChild(details(r));
  }

  const LABELS = { biology: "Heartbeat", physics: "Physics", reasoner: "Gemini video", visual: "Pixel artifacts", provenance: "File" };

  function details(r) {
    const d = document.createElement("div");
    d.className = "pp-details";
    const votes = (r.measurement?.votes || []).map((v) =>
      `<div class="pp-row"><span class="${v.verdict === "FAKE" ? "pp-f" : "pp-r"}">${esc(v.verdict)}</span><span><b>${esc(v.source)}</b>: ${esc(v.reason)}</span></div>`).join("");
    const sums = Object.entries(LABELS).map(([k, label]) => r.summaries?.[k]
      ? `<div class="pp-row pp-muted"><span><b>${esc(label)}:</b> ${esc(String(r.summaries[k]).slice(0, 220))}</span></div>` : "").join("");
    const AV = { pulse: "🫀", newton: "🍎", sherlock: "🔍" };
    const debate = (r.debate || []).map((m) =>
      `<div class="pp-row"><span>${AV[m.agent] || "🤖"}</span><span><b>${esc(m.name)}</b> <span class="${m.verdict === "FAKE" ? "pp-f" : m.verdict === "REAL" ? "pp-r" : "pp-muted"}">${esc(m.verdict || "error")} ${m.confidence ?? ""}%</span> <span class="pp-muted">R${m.round}</span><br>${esc(m.argument)}</span></div>`).join("");
    const viol = (r.reasoner_violations || []).map((x) => `<div class="pp-row"><span class="pp-f">${esc(x.t)}</span><span>${esc(x.what)}</span></div>`).join("");
    const panel = r.panel ? `<div class="pp-muted">Measurements ${Math.round((r.measurement?.share ?? 0.6) * 100)}% of verdict (score ${(r.measurement?.score ?? 0).toFixed(2)}) · agents ${Math.round((r.panel.share ?? 0.4) * 100)}% (score ${(r.panel.score ?? 0).toFixed(2)})</div>` : "";
    const gate = r.gated ? `<div class="pp-row pp-muted"><span>🛑 ${esc(r.gate_reason)}</span></div>` : "";
    d.innerHTML = `${panel}${gate}<div><b>Measurement votes</b></div>${votes || '<div class="pp-muted">No model gave a usable signal.</div>'}
      ${debate ? `<div style="margin-top:6px"><b>Agent debate</b>${r.early_stop ? ' <span class="pp-muted">(stopped early: unanimous)</span>' : ""}</div>${debate}` : ""}
      ${viol ? `<div style="margin-top:6px"><b>Seen by Gemini</b></div>${viol}` : ""}
      <div style="margin-top:6px"><b>Models</b></div>${sums}
      <div class="pp-muted" style="margin-top:6px">${esc(r.timings?.total ?? "?")} ms on the server${r.cached ? " · cached" : ""}</div>`;
    d.addEventListener("click", (e) => e.stopPropagation());
    return d;
  }

  function fadeLater(st, el) {
    if (st.openDetails) return;
    setTimeout(() => el.classList.add("pp-fade"), 4000);
  }

  // ---------- identity ----------
  function videoKey(v) {
    if (platform === "x") {
      const a = v.closest("article")?.querySelector('a[href*="/status/"]');
      if (a) return `x:${new URL(a.href).pathname.split("/").slice(0, 4).join("/")}`;
    }
    if (platform === "youtube") {
      const u = new URL(location.href);
      if (u.pathname.startsWith("/shorts/")) return `yt:${u.pathname}`;
      if (u.searchParams.get("v")) return `yt:${u.searchParams.get("v")}`;
    }
    if (platform === "instagram") {
      const a = v.closest("article")?.querySelector('a[href*="/p/"], a[href*="/reel/"]');
      if (a) return `ig:${new URL(a.href).pathname}`;
      if (/\/(reel|reels|p)\//.test(location.pathname)) return `ig:${location.pathname}`;
    }
    const src = v.currentSrc || v.src || "";
    return src && !src.startsWith("blob:") ? `src:${src.slice(0, 200)}` : `page:${location.pathname}:${Math.round(v.duration || 0)}`;
  }

  // ---------- recording ----------
  function pickMime() {
    for (const m of ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"]) {
      if (window.MediaRecorder && MediaRecorder.isTypeSupported(m)) return m;
    }
    return "";
  }

  function record(st) {
    return new Promise((resolve, reject) => {
      const v = st.v;
      let stream;
      try {
        stream = v.captureStream ? v.captureStream() : v.mozCaptureStream();
      } catch (e) {
        reject(Object.assign(new Error("blocked"), { blocked: true }));
        return;
      }
      const tracks = stream.getVideoTracks();
      if (!tracks.length) { reject(new Error("abort")); return; }
      const rec = new MediaRecorder(new MediaStream(tracks), { mimeType: pickMime(), videoBitsPerSecond: 8_000_000 });
      const chunks = [];
      let aborted = false;
      const started = performance.now();
      rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      rec.onstop = () => {
        clearInterval(watch);
        tracks.forEach((t) => t.stop());
        if (aborted) reject(new Error("abort"));
        else resolve(new Blob(chunks, { type: "video/webm" }));
      };
      const watch = setInterval(() => {
        st.progress = performance.now() - started;
        render(st);
        // Scrolled away or paused: give up, try again when it's back on screen.
        if (v.paused || (visibility.get(v) || 0) < 0.3 || !v.isConnected || videoKey(v) !== st.key) {
          aborted = true;
          rec.stop();
        } else if (st.progress >= RECORD_MS) {
          rec.stop();
        }
      }, 500);
      rec.start(1000);
    });
  }

  function toDataUrl(blob) {
    return new Promise((res, rej) => {
      const fr = new FileReader();
      fr.onload = () => res(fr.result);
      fr.onerror = () => rej(fr.error);
      fr.readAsDataURL(blob);
    });
  }

  async function scan(st) {
    recording = true;
    st.status = "recording";
    st.progress = 0;
    render(st);
    let blob;
    try {
      blob = await record(st);
    } catch (e) {
      recording = false;
      st.status = e && e.blocked ? "blocked" : "idle";
      render(st);
      return;
    }
    recording = false;
    st.status = "analysing";
    st.sentAt = performance.now();
    render(st);
    const tick = setInterval(() => st.status === "analysing" && render(st), 1000);
    pending += 1;
    try {
      const resp = await chrome.runtime.sendMessage({ type: "scan", clip: await toDataUrl(blob), key: st.key, platform });
      if (!resp?.ok) throw new Error(resp?.error || "API offline");
      st.result = resp.result;
      st.status = "done";
      results.set(st.key, resp.result);
    } catch (e) {
      st.status = "error";
      st.error = /fetch|offline|Failed/i.test(String(e.message)) ? "API offline — start the backend" : String(e.message).slice(0, 60);
    } finally {
      clearInterval(tick);
      pending -= 1;
      render(st);
    }
  }

  // ---------- scheduler ----------
  function candidate() {
    let best = null, bestVis = VISIBLE;
    for (const st of states.values()) {
      const v = st.v;
      const vis = visibility.get(v) || 0;
      const r = v.getBoundingClientRect();
      if (vis < VISIBLE || v.paused || v.readyState < 2 || r.width < MIN_SIDE_PX || r.height < MIN_SIDE_PX) continue;
      if (st.status !== "idle") continue;
      st.key = videoKey(v);
      if (results.has(st.key)) { st.result = results.get(st.key); st.status = "done"; render(st); continue; }
      if (vis >= bestVis) { best = st; bestVis = vis; }
    }
    return best;
  }

  setInterval(() => {
    document.querySelectorAll("video").forEach(track);
    // Shorts/Reels reuse one <video> element and swap the source: re-check when the key changes.
    for (const st of states.values()) {
      if (["done", "blocked", "error"].includes(st.status) && st.key && videoKey(st.v) !== st.key) {
        Object.assign(st, { status: "idle", result: null, key: null, openDetails: false });
        render(st);
      }
    }
    if (!settings.enabled || recording || pending >= MAX_PENDING) return;
    const st = candidate();
    if (st) scan(st);
  }, 600);
})();
