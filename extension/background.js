// Clicking the toolbar icon opens the side panel (the plain report view).
chrome.sidePanel
  .setPanelBehavior({ openPanelOnActionClick: true })
  .catch((error) => console.error(error));

// The coach card on chess.com talks to the local server through here:
// a request from the page itself to 127.0.0.1 would be blocked by the browser.
const SERVER = "http://127.0.0.1:8000";

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type !== "api") return false;
  fetch(SERVER + msg.path, {
    method: msg.method || "GET",
    headers: msg.body ? { "Content-Type": "application/json" } : undefined,
    body: msg.body ? JSON.stringify(msg.body) : undefined,
  })
    .then(async (r) => sendResponse({ ok: r.ok, status: r.status, data: await r.json().catch(() => null) }))
    .catch(() => sendResponse({ ok: false, status: 0, data: null }));
  return true; // keeps sendResponse alive for the async fetch
});
