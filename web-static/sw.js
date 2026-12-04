/* 静态版 Service Worker：缓存页面、数据和 Pyodide CDN 资源。 */

const VERSION = "v13";
const ASSET_VERSION = "v9";
const CORE_CACHE = `wow-gear-core-${VERSION}`;
const CDN_CACHE = `wow-gear-pyodide-${VERSION}`;

const CORE_FILES = [
  "./",
  "./index.html",
  "./worker.js",
  "./pyodide-module.js",
  "./default-blocklist.js",
  "./worker_py.py",
  "./solve_gear.py",
  "./solver_items.csv",
  "./solver_sets.csv",
  `./worker_py.py?v=${ASSET_VERSION}`,
  `./solve_gear.py?v=${ASSET_VERSION}`,
  `./solver_items.csv?v=${ASSET_VERSION}`,
  `./solver_sets.csv?v=${ASSET_VERSION}`,
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CORE_CACHE)
      .then((cache) => cache.addAll(CORE_FILES))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys
        .filter((key) => key.startsWith("wow-gear-") && key !== CORE_CACHE && key !== CDN_CACHE)
        .map((key) => caches.delete(key))
    )).then(() => self.clients.claim())
  );
});

function isPyodideCdn(url) {
  return url.hostname === "cdn.jsdelivr.net" && url.pathname.includes("/pyodide/");
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);

  if (url.origin === self.location.origin) {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached) return cached;
        return fetch(request).then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CORE_CACHE).then((cache) => cache.put(request, copy));
          }
          return response;
        }).catch(() => {
          if (request.mode === "navigate") return caches.match("./index.html");
          throw new Error("offline");
        });
      })
    );
    return;
  }

  if (isPyodideCdn(url)) {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached) return cached;
        return fetch(request).then((response) => {
          if (response.status === 200) {
            const copy = response.clone();
            caches.open(CDN_CACHE).then((cache) => cache.put(request, copy));
          }
          return response;
        });
      })
    );
  }
});
