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
  // In fullscreen only the fullscreen element is painted, so the overlay has to live inside it.
  document.addEventListener("fullscreenchange", () => (document.fullscreenElement || document.documentElement).appendChild(root));

  /** @type {Map<HTMLVideoElement, any>} */
  const states = new Map();
  const results = new Map(); // key -> result, so scrolling back (or reloading) doesn't rescan
  const CACHE_KEY = "pp_results", CACHE_MAX = 300;
  chrome.storage.local.get({ [CACHE_KEY]: [] }, (o) => { for (const [k, r] of o[CACHE_KEY]) if (!results.has(k)) results.set(k, r); });
  function remember(key, r) {
    if (!key || !["FAKE", "REAL"].includes(r.verdict)) return; // don't pin "can't tell"; a later scan may do better
    results.set(key, r);
    const slim = { ...r, summaries: undefined };
    chrome.storage.local.get({ [CACHE_KEY]: [] }, (o) => {
      const list = o[CACHE_KEY].filter(([k]) => k !== key);
      list.push([key, slim]);
      chrome.storage.local.set({ [CACHE_KEY]: list.slice(-CACHE_MAX) });
    });
  }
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
      tag.innerHTML = `<span class="pp-spin"></span><span>PulseProof · watching ${Math.min(10, Math.round(st.progress / 1000))}/10 s</span>
        <span class="pp-bar"><i style="width:${Math.min(100, st.progress / RECORD_MS * 100)}%"></i></span>`;
    } else if (st.status === "analysing") {
      const sec = Math.round((performance.now() - (st.sentAt || performance.now())) / 1000);
      const what = sec < 8 ? "uploading + 6 models" : sec < 18 ? "6 models running" : sec < 45 ? "agents debating" : "still working (server may be waking up)";
      tag.innerHTML = `<span class="pp-spin"></span><span>PulseProof · ${what} · ${sec} s</span>`;
    } else if (st.status === "blocked") {
      tag.textContent = "PulseProof · this player blocks reading the video";
      fadeLater(st, tag);
    } else if (st.status === "error") {
      tag.textContent = `PulseProof · ${st.error || "server unreachable"}`;
      fadeLater(st, tag);
    } else if (r) {
      const pct = `${r.p_ai}%`;
      if (r.verdict === "FAKE") {
        st.box.classList.add("pp-fake");
        tag.innerHTML = `<span class="pp-mark">!</span><span class="pp-grow">Likely AI-generated</span><span class="pp-dim">${esc(pct)} AI · why?</span>`;
      } else if (r.verdict === "POSSIBLY_AI" || (r.verdict === "INCONCLUSIVE" && r.score <= -0.1)) {
        st.box.classList.add("pp-maybe");
        tag.innerHTML = `<span class="pp-mark">?</span><span>Possibly AI · why?</span>`;
      } else if (r.verdict === "REAL") {
        st.box.classList.add("pp-real");
        tag.innerHTML = `<span class="pp-mark">✓</span><span>No AI signs · why?</span>`;
        fadeLater(st, tag);
      } else {
        tag.innerHTML = `<span>PulseProof can't tell · why?</span>`;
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
    if (r && st.openDetails) {
      const d = details(r);
      d.addEventListener("pp-close", () => { st.openDetails = false; render(st); });
      d.addEventListener("pp-again", () => {
        results.delete(st.key);
        Object.assign(st, { status: "idle", result: null, openDetails: false, forced: true });
        render(st);
      });
      st.box.appendChild(d);
    }
  }

  const LABELS = { biology: "Heartbeat", physics: "Physics", reasoner: "Gemini video", visual: "Pixel artifacts", provenance: "File" };

  function details(r) {
    const d = document.createElement("div");
    d.className = "pp-details";
    const votes = (r.measurement?.votes || []).map((v) =>
      `<div class="pp-row"><span class="${v.verdict === "FAKE" ? "pp-f" : "pp-r"}">${esc(v.verdict)}</span><span><b>${esc(v.source)}</b>: ${esc(v.reason)}</span></div>`).join("");
    const sums = Object.entries(LABELS).map(([k, label]) => r.summaries?.[k]
      ? `<div class="pp-row pp-muted"><span><b>${esc(label)}:</b> ${esc(String(r.summaries[k]).slice(0, 220))}</span></div>` : "").join("");
    const AV = { pulse: "DP", newton: "N", sherlock: "S" };
    const debate = (r.debate || []).map((m) =>
      `<div class="pp-row"><span class="pp-av pp-av-${esc(m.agent)}">${AV[m.agent] || "AI"}</span><span><b>${esc(m.name)}</b> <span class="${m.verdict === "FAKE" ? "pp-f" : m.verdict === "REAL" ? "pp-r" : "pp-muted"}">${esc(m.verdict || "error")} ${m.confidence ?? ""}%</span> <span class="pp-muted">R${m.round}</span><br>${esc(m.argument)}</span></div>`).join("");
    const viol = (r.reasoner_violations || []).map((x) => `<div class="pp-row"><span class="pp-f">${esc(x.t)}</span><span>${esc(x.what)}</span></div>`).join("");
    const panel = r.panel ? `<div class="pp-muted">Measurements ${Math.round((r.measurement?.share ?? 0.6) * 100)}% of verdict (score ${(r.measurement?.score ?? 0).toFixed(2)}) · agents ${Math.round((r.panel.share ?? 0.4) * 100)}% (score ${(r.panel.score ?? 0).toFixed(2)})</div>` : "";
    const gate = r.gated ? `<div class="pp-note">${esc(r.gate_reason)}</div>` : "";
    d.innerHTML = `<div class="pp-head"><b>PulseProof · ${esc(r.verdict === "FAKE" ? "Likely AI" : r.verdict === "REAL" ? "Real" : "Can't tell")}</b><span class="pp-x">×</span></div>${panel}${gate}<div class="pp-h">Measurement votes</div>${votes || '<div class="pp-muted">No model gave a usable signal.</div>'}
      ${debate ? `<div class="pp-h">Agent debate</div><div>${r.early_stop ? ' <span class="pp-muted">(stopped early: unanimous)</span>' : ""}</div>${debate}` : ""}
      ${viol ? `<div class="pp-h">Seen by Gemini</div>${viol}` : ""}
      ${sums ? `<div class="pp-h">Models</div>${sums}` : ""}
      <div class="pp-foot"><span>${((r.timings?.total ?? 0) / 1000).toFixed(1)} s on the server${r.cached ? " · cached" : ""}</span><a class="pp-again">Check again</a></div>`;
    d.addEventListener("click", (e) => e.stopPropagation());
    d.querySelector(".pp-x").addEventListener("click", () => { d.dispatchEvent(new CustomEvent("pp-close", { bubbles: true })); });
    d.querySelector(".pp-again").addEventListener("click", () => { d.dispatchEvent(new CustomEvent("pp-again", { bubbles: true })); });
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
      remember(st.key, resp.result);
    } catch (e) {
      st.status = "error";
      st.error = String(e.message).slice(0, 70);
      // Network blips and timeouts are usually temporary: try this video once more.
      if (!st.retried) {
        st.retried = true;
        st.error += " · retrying in 15 s";
        setTimeout(() => { if (st.status === "error") { st.status = "idle"; render(st); } }, 15000);
      }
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
      if (results.has(st.key) && !st.forced) { st.result = { ...results.get(st.key), cached: true }; st.status = "done"; render(st); continue; }
      st.forced = false;
      if (vis >= bestVis) { best = st; bestVis = vis; }
    }
    return best;
  }

  setInterval(() => {
    document.querySelectorAll("video").forEach(track);
    // Shorts/Reels reuse one <video> element and swap the source: re-check when the key changes.
    for (const st of states.values()) {
      if (["done", "blocked", "error"].includes(st.status) && st.key && videoKey(st.v) !== st.key) {
        Object.assign(st, { status: "idle", result: null, key: null, openDetails: false, retried: false });
        render(st);
      }
    }
    if (!settings.enabled || recording || pending >= MAX_PENDING) return;
    const st = candidate();
    if (st) scan(st);
  }, 600);
})();
