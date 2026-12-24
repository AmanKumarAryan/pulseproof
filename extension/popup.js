const DEFAULTS = { apiBase: "http://127.0.0.1:8000", enabled: true, showReal: true };
const $ = (id) => document.getElementById(id);

async function load() {
  const s = { ...DEFAULTS, ...(await chrome.storage.sync.get(Object.keys(DEFAULTS))) };
  $("enabled").checked = s.enabled;
  $("showReal").checked = s.showReal;
  $("apiBase").value = s.apiBase;
  const c = await chrome.storage.session.get({ scanned: 0, flagged: 0 });
  $("scanned").textContent = c.scanned;
  $("flagged").textContent = c.flagged;
  const h = await chrome.runtime.sendMessage({ type: "health" });
  const el = $("api");
  if (h && h.ok) {
    el.className = "api ok";
    el.textContent = `API connected · Gemini ${h.data.gemini ? "on" : "off"}`;
  } else {
    el.className = "api bad";
    el.textContent = "API offline: start the PulseProof backend";
  }
}

$("enabled").addEventListener("change", (e) => chrome.storage.sync.set({ enabled: e.target.checked }));
$("showReal").addEventListener("change", (e) => chrome.storage.sync.set({ showReal: e.target.checked }));
$("save").addEventListener("click", async () => {
  const v = $("apiBase").value.trim().replace(/\/+$/, "");
  if (!/^https?:\/\//.test(v)) return;
  await chrome.storage.sync.set({ apiBase: v });
  load();
});
load();
