
const CACHE_NAME = "meteo-radar-sanse-v3";

const APP_SHELL = [
  "./",
  "./index.html",
  "./ensembles.html",
  "./manifest.webmanifest",
  "./icons/icon.svg",
  "./icons/icon-192.png",
  "./icons/icon-512.png"
];

const scopeURL = new URL(self.registration.scope);
const indexURL = new URL("./index.html", scopeURL);
const ensemblesURL = new URL("./ensembles.html", scopeURL);
const radarURL = new URL("./data/radar.json", scopeURL);
const ensembleDataURL = new URL("./data/ensemble.json", scopeURL);

const indexRequest = new Request(indexURL.href);
const ensemblesRequest = new Request(ensemblesURL.href);
const radarRequest = new Request(radarURL.href);
const ensembleDataRequest = new Request(ensembleDataURL.href);

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(APP_SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(
        keys
          .filter(key =>
            key.startsWith("meteo-radar-sanse-") &&
            key !== CACHE_NAME
          )
          .map(key => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", event => {
  const request = event.request;

  if (request.method !== "GET") return;

  const url = new URL(request.url);

  if (url.origin !== self.location.origin) return;

  // Datos del radar principal:
  // conexión primero y caché como respaldo.
  if (url.pathname === radarURL.pathname) {
    event.respondWith(
      fetch(request)
        .then(response => {
          if (response.ok) {
            const copy = response.clone();

            event.waitUntil(
              caches.open(CACHE_NAME)
                .then(cache => cache.put(radarRequest, copy))
            );
          }

          return response;
        })
        .catch(async () => {
          const cache = await caches.open(CACHE_NAME);
          const cached = await cache.match(radarRequest);

          return cached || new Response(
            "No hay datos del radar guardados para consultar sin conexión.",
            {
              status: 503,
              headers: {
                "Content-Type": "text/plain; charset=utf-8"
              }
            }
          );
        })
    );

    return;
  }

  // Datos de Ensembles:
  // conexión primero y última versión disponible como respaldo.
  // La URL de caché es fija aunque la página añada ?v=timestamp.
  if (url.pathname === ensembleDataURL.pathname) {
    event.respondWith(
      fetch(request)
        .then(response => {
          if (response.ok) {
            const copy = response.clone();

            event.waitUntil(
              caches.open(CACHE_NAME)
                .then(cache => cache.put(ensembleDataRequest, copy))
            );
          }

          return response;
        })
        .catch(async () => {
          const cache = await caches.open(CACHE_NAME);
          const cached = await cache.match(ensembleDataRequest);

          return cached || new Response(
            JSON.stringify({
              error: "No hay datos de Ensembles guardados todavía."
            }),
            {
              status: 503,
              headers: {
                "Content-Type": "application/json; charset=utf-8"
              }
            }
          );
        })
    );

    return;
  }

  // Navegación: cada página conserva su propia copia.
  if (request.mode === "navigate") {
    let pageRequest = null;

    if (
      url.pathname === scopeURL.pathname ||
      url.pathname === indexURL.pathname
    ) {
      pageRequest = indexRequest;
    } else if (url.pathname === ensemblesURL.pathname) {
      pageRequest = ensemblesRequest;
    }

    event.respondWith(
      fetch(request)
        .then(response => {
          if (response.ok && pageRequest) {
            const copy = response.clone();

            event.waitUntil(
              caches.open(CACHE_NAME)
                .then(cache => cache.put(pageRequest, copy))
            );
          }

          return response;
        })
        .catch(async () => {
          if (pageRequest) {
            const cache = await caches.open(CACHE_NAME);
            const cached = await cache.match(pageRequest);

            if (cached) return cached;
          }

          return new Response(
            "Esta página no está disponible sin conexión.",
            {
              status: 503,
              headers: {
                "Content-Type": "text/plain; charset=utf-8"
              }
            }
          );
        })
    );

    return;
  }

  // Resto de recursos locales: caché primero.
  event.respondWith(
    caches.open(CACHE_NAME)
      .then(async cache => {
        const cached = await cache.match(request);

        if (cached) return cached;

        return fetch(request);
      })
  );
});
