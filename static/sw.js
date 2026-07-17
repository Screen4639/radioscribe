// Minimal service worker: caches the static app shell so the dashboard is
// installable as a PWA. The live feed and history data are always fetched
// fresh from the network -- this does not provide offline transcripts.
// The placeholder token below in CACHE's value is substituted with the
// running app's VERSION by the dedicated /static/sw.js route in webapp.py
// (not served as a plain static file) -- ties the shell cache's lifetime to
// a release, so upgrading RadioScribe automatically busts old cached
// app.js/style.css instead of requiring users to manually clear site data
// to see a UI update.
const CACHE = "radioscribe-shell-__CACHE_VERSION__";
const SHELL = ["/static/style.css", "/static/app.js", "/static/manifest.json"];

self.addEventListener("install", function (event) {
  event.waitUntil(caches.open(CACHE).then(function (cache) { return cache.addAll(SHELL); }));
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
    })
  );
  self.clients.claim();
});

self.addEventListener("fetch", function (event) {
  if (SHELL.some(function (path) { return event.request.url.endsWith(path); })) {
    event.respondWith(
      caches.match(event.request).then(function (cached) { return cached || fetch(event.request); })
    );
  }
});
