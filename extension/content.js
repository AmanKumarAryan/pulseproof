// PulseProof content script: finds the video you're watching, grabs ~3 s of frames from it,
// sends them with the post's text to the API, and draws the verdict on top of the video.
(() => {
  if (window.__pulseproof) return;
  window.__pulseproof = true;

  const SEQ_FRAMES = 36;          // 3 s at 12 fps (two overlapping 2-s windows for motion-path analysis)
  const SEQ_FPS = 12;
  const SEQ_SIDE = 448;           // smaller frames + JPEG noise bend the motion path, see sim_extension.py
  const STILL_SIDE = 720;
  const MIN_SIDE_PX = 160;        // ignore thumbnails and avatars
  const VISIBLE = 0.6;
  const MAX_CAPTURES = 2;         // second capture only when the first is unsure

  const host = location.hostname;
  const platform = /youtube/.test(host) ? "youtube" : /instagram/.test(host) ? "instagram" : /(^|\.)x\.com$|twitter/.test(host) ? "x" : "web";

  let settings = { enabled: true, showReal: true };
  chrome.storage.sync.get(settings, (s) => (settings = { ...settings, ...s }));
  chrome.storage.onChanged.addListener((ch) => {
    for (const k of Object.keys(ch)) settings[k] = ch[k].newValue;
    if (!settings.enabled) for (const st of states.values()) hide(st);
  });

  // ---------- overlay ----------
  const root = document.createElement("div");
  root.id = "pp-root";
  document.documentElement.appendChild(root);

  /** @type {Map<HTMLVideoElement, any>} */
  const states = new Map();
  const results = new Map(); // key -> result, so scrolling back doesn't rescan
  const visibility = new WeakMap();
  let busy = false;

  const io = new IntersectionObserver((entries) => {
    for (const e of entries) visibility.set(e.target, e.intersectionRatio);
  }, { threshold: [0, 0.3, 0.6, 0.9] });

  function track(v) {
    if (states.has(v)) return;
    const box = document.createElement("div");
    box.className = "pp-box";
    box.style.display = "none";
    root.appendChild(box);
    states.set(v, { v, box, status: "idle", captures: 0, key: null, result: null, openDetails: false });
    io.observe(v);
  }

  function hide(st) { st.box.style.display = "none"; }

  function place(st) {
    const r = st.v.getBoundingClientRect();
    const vis = visibility.get(st.v) || 0;
    if (!settings.enabled || st.status === "idle" || vis < 0.05 || r.width < MIN_SIDE_PX || r.height < MIN_SIDE_PX || !st.v.isConnected) {
      hide(st);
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
    if (st.status === "checking") {
      tag.innerHTML = `<span class="pp-spin"></span><span>PulseProof · checking…</span>`;
    } else if (st.status === "blocked") {
      tag.textContent = "PulseProof · can't read this video";
      fadeLater(st, tag);
    } else if (st.status === "error") {
      tag.textContent = `PulseProof · ${st.error || "API offline"}`;
      fadeLater(st, tag);
    } else if (r) {
      const pct = `${r.p_ai}%`;
      if (r.verdict === "FAKE") {
        st.box.classList.add("pp-fake");
        tag.innerHTML = `<span>⚠ Likely AI-generated</span><span>${esc(pct)} · details ▾</span>`;
      } else if (r.verdict === "POSSIBLY_AI") {
        st.box.classList.add("pp-maybe");
        tag.innerHTML = `<span>⚠ Possibly AI · ${esc(pct)}</span>`;
      } else if (r.verdict === "REAL") {
        if (!settings.showReal) { st.box.style.display = "none"; return; }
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

  function details(r) {
    const d = document.createElement("div");
    d.className = "pp-details";
    const votes = (r.votes || []).map((v) => `<div class="pp-row"><span class="${v.verdict === "FAKE" ? "pp-f" : "pp-r"}">${esc(v.verdict)}</span><span><b>${esc(v.source)}</b>: ${esc(v.reason)}</span></div>`).join("");
    const ctx = r.context && r.context.available ? `<div class="pp-row"><span class="pp-muted">Context check (${esc(r.context.p_ai)}% AI): ${esc(r.context.reason)}</span></div>` : "";
    d.innerHTML = `<div><b>Why</b></div>${votes || '<div class="pp-muted">No strong signals either way.</div>'}${ctx}
      <div class="pp-muted" style="margin-top:6px">Motion path ${esc(r.temporal?.curvature ?? "–")}° · pixel score ${r.visual ? Math.round(r.visual.p_fake * 100) + "%" : "–"} · ${esc(r.timings?.total ?? "?")} ms${r.cached ? " · cached" : ""}</div>`;
    d.addEventListener("click", (e) => e.stopPropagation());
    return d;
  }

  function fadeLater(st, el) {
    if (st.openDetails) return;
    setTimeout(() => el.classList.add("pp-fade"), 4000);
  }

  // ---------- identity & text ----------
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

  const textOf = (el, n = 1500) => (el ? (el.innerText || "").replace(/\s+\n/g, "\n").trim().slice(0, n) : "");

  function nearbyText(v) {
    let el = v.parentElement;
    for (let i = 0; el && i < 10; i++, el = el.parentElement) {
      const t = (el.innerText || "").trim();
      if (t.length >= 80) return t.slice(0, 2000);
    }
    return "";
  }

  function collectText(v) {
    const out = { caption: "", nearby: "", comments: "", labels: "" };
    if (platform === "x") {
      const art = v.closest("article");
      out.caption = textOf(art?.querySelector('[data-testid="tweetText"]'));
      out.nearby = textOf(art, 2000);
      const replies = [...document.querySelectorAll('article [data-testid="tweetText"]')].filter((n) => !art?.contains(n)).slice(0, 12);
      out.comments = replies.map((n) => textOf(n, 200)).join("\n");
    } else if (platform === "youtube") {
      const reel = v.closest("ytd-reel-video-renderer, ytm-reel-player-overlay-renderer");
      out.caption = textOf(reel?.querySelector("h2, yt-shorts-video-title-view-model, .ytShortsVideoTitleViewModelShortsVideoTitle"))
        || textOf(document.querySelector("#title h1, h1.ytd-watch-metadata"));
      out.labels = textOf(document.querySelector("#description, ytd-text-inline-expander, ytd-how-this-was-made-section-view-model"), 2500);
      out.nearby = reel ? textOf(reel, 1500) : "";
      out.comments = [...document.querySelectorAll("#content-text")].slice(0, 15).map((n) => textOf(n, 200)).join("\n");
    } else {
      const art = v.closest("article") || v.closest('[role="dialog"]');
      out.nearby = art ? textOf(art, 2500) : nearbyText(v);
      out.caption = out.nearby.slice(0, 1000);
    }
    if (!out.nearby) out.nearby = nearbyText(v);
    return out;
  }

  // ---------- frame capture ----------
  function canvasFor(v, side) {
    const w = v.videoWidth, h = v.videoHeight;
    const s = Math.min(1, side / Math.max(w, h));
    const c = document.createElement("canvas");
    c.width = Math.max(2, Math.round(w * s));
    c.height = Math.max(2, Math.round(h * s));
    return c;
  }

  function grab(v, c, q) {
    const ctx = c.getContext("2d", { willReadFrequently: false });
    ctx.drawImage(v, 0, 0, c.width, c.height);
    return c.toDataURL("image/jpeg", q); // throws SecurityError if the video is cross-origin ("tainted")
  }

  function nextFrame(v) {
    return new Promise((res) => {
      if (v.requestVideoFrameCallback) v.requestVideoFrameCallback(() => res());
      else setTimeout(res, 1000 / SEQ_FPS);
    });
  }

  async function capture(st) {
    const v = st.v;
    const seqC = canvasFor(v, SEQ_SIDE), stillC = canvasFor(v, STILL_SIDE);
    const seq = [], stills = [];
    let last = -1;
    const t0 = performance.now();
    while (seq.length < SEQ_FRAMES) {
      await nextFrame(v);
      if (v.paused || (visibility.get(v) || 0) < 0.3 || !v.isConnected) throw new Error("abort");
      if (performance.now() - t0 > 9000) break; // slow/stalled video: send what we have
      const now = performance.now();
      if (last >= 0 && now - last < 1000 / SEQ_FPS - 4) continue; // pace to 12 fps; only new frames (rVFC)
      last = now;
      seq.push(grab(v, seqC, 0.92));
      if (seq.length === 1 || seq.length === SEQ_FRAMES / 2 || seq.length === SEQ_FRAMES) stills.push(grab(v, stillC, 0.9));
    }
    return { seq, stills };
  }

  async function scan(st) {
    busy = true;
    st.status = "checking";
    st.key = st.key || videoKey(st.v);
    render(st);
    try {
      const { seq, stills } = await capture(st);
      if (seq.length < 16) throw new Error("abort");
      const payload = {
        key: st.key, // the server caches only final verdicts
        platform,
        url: location.href,
        sequence: seq,
        stills,
        text: collectText(st.v),
        duration: st.v.duration || null,
        prior_windows: st.result?.temporal?.all_windows || null,
        prior_pixel: st.result?.visual?.all_frames || null,
      };
      const resp = await chrome.runtime.sendMessage({ type: "scan", payload });
      if (!resp?.ok) throw Object.assign(new Error(resp?.error || "API offline"), { api: true });
      st.captures += 1;
      st.result = resp.result;
      st.status = "done";
      if (resp.result.final || st.captures >= MAX_CAPTURES) results.set(st.key, resp.result);
      else st.status = "retry";
    } catch (e) {
      if (e && e.name === "SecurityError") st.status = "blocked";
      else if (e && e.api) { st.status = "error"; st.error = "API offline — start the backend"; }
      else st.status = st.result ? "done" : "idle"; // scrolled away / paused: try again later
    } finally {
      busy = false;
      if (st.status !== "retry" || st.result) render(st);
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
      if (!["idle", "retry"].includes(st.status)) continue;
      const key = videoKey(v);
      if (st.key && st.key !== key) { Object.assign(st, { status: "idle", captures: 0, result: null, key }); } // feed reused the element
      st.key = key;
      if (results.has(key)) { st.result = results.get(key); st.status = "done"; render(st); continue; }
      if (vis >= bestVis) { best = st; bestVis = vis; }
    }
    return best;
  }

  setInterval(() => {
    document.querySelectorAll("video").forEach(track);
    // A reused <video> element (Shorts/Reels swap the source) must be re-checked.
    for (const st of states.values()) {
      if (st.status === "done" && st.key && videoKey(st.v) !== st.key) {
        Object.assign(st, { status: "idle", captures: 0, result: null, key: null, openDetails: false });
        render(st);
      }
    }
    if (!settings.enabled || busy) return;
    const st = candidate();
    if (st) scan(st);
  }, 600);
})();
