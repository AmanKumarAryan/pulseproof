// Service worker: relays scans from content scripts to the PulseProof API (content scripts can't
// call it directly because of page CORS), and keeps simple per-session counters.

const DEFAULTS = { apiBase: "http://127.0.0.1:8000", enabled: true, showReal: true };

async function settings() {
  return { ...DEFAULTS, ...(await chrome.storage.sync.get(Object.keys(DEFAULTS))) };
}

async function bump(field) {
  const s = await chrome.storage.session.get({ scanned: 0, flagged: 0 });
  s[field] = (s[field] || 0) + 1;
  await chrome.storage.session.set(s);
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  (async () => {
    const { apiBase } = await settings();
    if (msg.type === "scan") {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 150000);
      try {
        const clip = await (await fetch(msg.clip)).blob(); // data: URL from the content script
        const fd = new FormData();
        fd.append("file", clip, "clip.webm");
        fd.append("key", msg.key || "");
        fd.append("platform", msg.platform || "web");
        const r = await fetch(`${apiBase}/api/scan`, { method: "POST", body: fd, signal: ctl.signal });
        if (!r.ok) throw new Error(`API HTTP ${r.status}`);
        const result = await r.json();
        await bump("scanned");
        if (result.verdict === "FAKE") await bump("flagged");
        sendResponse({ ok: true, result });
      } catch (e) {
        sendResponse({ ok: false, error: String(e && e.message ? e.message : e) });
      } finally {
        clearTimeout(timer);
      }
    } else if (msg.type === "health") {
      try {
        const r = await fetch(`${apiBase}/api/health`);
        sendResponse({ ok: r.ok, data: await r.json() });
      } catch (e) {
        sendResponse({ ok: false, error: String(e) });
      }
    }
  })();
  return true; // keep the channel open for the async reply
});
