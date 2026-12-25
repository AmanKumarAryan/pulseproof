// Service worker: relays scans from content scripts to the PulseProof API (content scripts can't call it
// directly because of page CORS), keeps per-session counters and shows the flagged count on the icon.
importScripts("config.js");

async function settings() {
  return { ...DEFAULTS, ...(await chrome.storage.sync.get(Object.keys(DEFAULTS))) };
}

async function bump(field) {
  const s = await chrome.storage.session.get({ scanned: 0, flagged: 0 });
  s[field] = (s[field] || 0) + 1;
  await chrome.storage.session.set(s);
  chrome.action.setBadgeBackgroundColor({ color: "#e5484d" });
  chrome.action.setBadgeText({ text: s.flagged ? String(s.flagged) : "" });
}

function explain(e, apiBase) {
  const m = String(e && e.message ? e.message : e);
  if (/abort/i.test(m)) return "server took too long";
  if (/Failed to fetch|NetworkError/i.test(m)) return apiBase.startsWith("http://127.0.0.1") || apiBase.includes("localhost")
    ? "local server offline (run ./dev.sh)" : "server unreachable";
  return m.slice(0, 80);
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    const { apiBase } = await settings();
    if (msg.type === "scan") {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 180000); // includes a cold start on the hosted server
      try {
        const clip = await (await fetch(msg.clip)).blob(); // data: URL from the content script
        const fd = new FormData();
        fd.append("file", clip, "clip.webm");
        fd.append("key", msg.key || "");
        fd.append("platform", msg.platform || "web");
        const r = await fetch(`${apiBase}/api/scan`, { method: "POST", body: fd, signal: ctl.signal });
        if (!r.ok) throw new Error(r.status === 413 ? "clip too large" : `server error ${r.status}`);
        const result = await r.json();
        await bump("scanned");
        if (result.verdict === "FAKE") await bump("flagged");
        sendResponse({ ok: true, result });
      } catch (e) {
        sendResponse({ ok: false, error: explain(e, apiBase) });
      } finally {
        clearTimeout(timer);
      }
    } else if (msg.type === "health") {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 60000);
      try {
        const r = await fetch(`${apiBase}/api/health`, { signal: ctl.signal });
        sendResponse({ ok: r.ok, data: await r.json(), apiBase });
      } catch (e) {
        sendResponse({ ok: false, error: explain(e, apiBase), apiBase });
      } finally {
        clearTimeout(timer);
      }
    }
  })();
  return true; // keep the channel open for the async reply
});
