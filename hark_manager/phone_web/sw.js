// Hark Manager phone page: minimal service worker so Android Chrome offers "Add to Home screen".
// Nothing is cached (live data only); when the PC cannot be reached the page shows a short offline note.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => new Response(
    "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>" +
    "<body style='background:#0f1216;color:#f2f4f8;font:22px system-ui;padding:28px'><h2>PC se rabta nahi</h2>" +
    "<p>Hark Browser Manager band hai, Phone Link OFF hai, ya link badal gaya (Manager restart). PC par Settings &rarr; Phone Link &rarr; Show QR se naya link scan karein.</p>",
    { headers: { "Content-Type": "text/html; charset=utf-8" } })));
});
