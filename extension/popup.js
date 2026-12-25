const $ = (id) => document.getElementById(id);
const modeOf = (b) => (b === HOSTED ? "hosted" : b === LOCAL ? "local" : "custom");

async function health() {
  const el = $("api");
  el.className = "api";
  el.textContent = "Checking server… (the hosted one can take ~20 s to wake)";
  const h = await chrome.runtime.sendMessage({ type: "health" });
  if (h && h.ok) {
    el.className = "api ok";
    el.textContent = `Connected · Gemini ${h.data.gemini ? "on" : "off"}`;
  } else {
    el.className = "api bad";
    el.textContent = `Not connected: ${h?.error || "unknown error"}`;
  }
}

async function load() {
  const s = { ...DEFAULTS, ...(await chrome.storage.sync.get(Object.keys(DEFAULTS))) };
  $("enabled").checked = s.enabled;
  $("showReal").checked = s.showReal;
  $("apiBase").value = s.apiBase;
  const m = modeOf(s.apiBase);
  document.querySelectorAll("#seg button").forEach((b) => b.classList.toggle("on", b.dataset.v === m));
  $("apiBase").hidden = m !== "custom";
  const c = await chrome.storage.session.get({ scanned: 0, flagged: 0 });
  $("scanned").textContent = c.scanned;
  $("flagged").textContent = c.flagged;
  health();
}

async function setBase(v) {
  v = v.trim().replace(/\/+$/, "");
  if (!/^https?:\/\//.test(v)) return;
  if (v !== HOSTED && v !== LOCAL) {
    const ok = await chrome.permissions.request({ origins: [`${new URL(v).origin}/*`] }).catch(() => false);
    if (!ok) return;
  }
  await chrome.storage.sync.set({ apiBase: v });
  $("ver").textContent = chrome.runtime.getManifest().version;
load();
}

$("seg").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.v === "hosted") setBase(HOSTED);
  else if (b.dataset.v === "local") setBase(LOCAL);
  else { document.querySelectorAll("#seg button").forEach((x) => x.classList.toggle("on", x === b)); $("apiBase").hidden = false; $("apiBase").focus(); }
});
$("apiBase").addEventListener("change", (e) => setBase(e.target.value));
$("enabled").addEventListener("change", (e) => chrome.storage.sync.set({ enabled: e.target.checked }));
$("showReal").addEventListener("change", (e) => chrome.storage.sync.set({ showReal: e.target.checked }));
$("clear").addEventListener("click", async () => { await chrome.storage.local.remove("pp_results"); $("clear").textContent = "Forgotten. Reload the page to rescan."; });
$("ver").textContent = chrome.runtime.getManifest().version;
load();
