// Hark Manager phone page: minimal service worker so Android Chrome offers "Add to Home screen".
// Nothing is cached (live data only); when the PC cannot be reached the page shows a short offline note.
// App version (stamped by the PC when it serves this file, v1.0.33): __HBM_PAGE_VERSION__ . A new version makes this
// file differ, so the phone installs the new worker at once (skipWaiting + clients.claim) after an update.
// v1.0.29: page loads and the app's own files are fetched with the ngrok-skip-browser-warning header, so a Fixed link
// (ngrok free plan) opens straight into the page from the Home-screen shortcut, never ngrok's "You are about to visit".
const OWN = /^\/(index\.html|manifest\.webmanifest|icon-\d+\.png|favicon\.ico)?$/;
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
function offline() {
  return new Response(
    "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>" +
    "<body style='background:#0f1216;color:#f2f4f8;font:22px system-ui;padding:28px'><h2>Can't reach your PC</h2>" +
    "<p>Hark Browser Manager is closed or restarting, Phone Link is OFF, or the Quick link changed (the Manager restarted). " +
    "Wait a moment and reload. With the Quick link: on the PC open Settings &rarr; Phone Link &rarr; Show QR and scan the new QR.</p>" +
    "<p><button onclick='location.reload()' style='font:inherit;padding:14px 22px;border-radius:14px'>Reload</button></p>",
    { headers: { "Content-Type": "text/html; charset=utf-8" } });
}
self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const u = new URL(req.url);
  if (u.origin !== self.location.origin) return;
  const nav = req.mode === "navigate";
  if (!nav && !OWN.test(u.pathname)) return;
  e.respondWith(fetch(req.url, { credentials: "same-origin", cache: "no-store", headers: { "ngrok-skip-browser-warning": "1" } })
    .catch(() => nav ? offline() : Response.error()));
});
