
const CACHE_NAME = "meteo-radar-sanse-v4";

const APP_SHELL = [
  "./",
  "./index.html",
  "./ensembles.html",
  "./mapas-cam.html",
  "./manifest.webmanifest",
  "./icons/icon.svg",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
  "./data/mapas_cam.json",
  "./data/mapas_cam_limite_oficial.geojson",
  "./data/avisos_aemet_cam.json"
];

const scopeURL = new URL(self.registration.scope);
const indexURL = new URL("./index.html", scopeURL);
const ensemblesURL = new URL("./ensembles.html", scopeURL);
const mapasURL = new URL("./mapas-cam.html", scopeURL);
const radarURL = new URL("./data/radar.json", scopeURL);
const ensembleDataURL = new URL("./data/ensemble.json", scopeURL);
const mapasDataURL = new URL("./data/mapas_cam.json", scopeURL);
const boundaryURL = new URL("./data/mapas_cam_limite_oficial.geojson", scopeURL);
const alertsURL = new URL("./data/avisos_aemet_cam.json", scopeURL);

const indexRequest = new Request(indexURL.href);
const ensemblesRequest = new Request(ensemblesURL.href);
const mapasRequest = new Request(mapasURL.href);
const radarRequest = new Request(radarURL.href);
const ensembleDataRequest = new Request(ensembleDataURL.href);
const mapasDataRequest = new Request(mapasDataURL.href);
const boundaryRequest = new Request(boundaryURL.href);
const alertsRequest = new Request(alertsURL.href);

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
          .filter(key => key.startsWith("meteo-radar-sanse-") && key !== CACHE_NAME)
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

  // RADAR PRINCIPAL: red primero y caché como respaldo.
  if (url.pathname === radarURL.pathname) {
    event.respondWith(
      fetch(request).then(async response => {
        if (response.ok) {
          const cache = await caches.open(CACHE_NAME);
          await cache.put(radarRequest, response.clone());
        }

        return response;
      }).catch(async () => {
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

  // ENSEMBLES: red primero y última versión guardada como respaldo.
  if (url.pathname === ensembleDataURL.pathname) {
    event.respondWith(
      fetch(request).then(async response => {
        if (response.ok) {
          const cache = await caches.open(CACHE_NAME);
          await cache.put(ensembleDataRequest, response.clone());
        }

        return response;
      }).catch(async () => {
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

  // MAPAS METEO CAM: datos recientes primero y última versión guardada como respaldo.
  if (url.pathname === mapasDataURL.pathname || url.pathname === alertsURL.pathname) {
    const stableRequest = url.pathname === mapasDataURL.pathname ? mapasDataRequest : alertsRequest;
    event.respondWith(
      fetch(request).then(async response => {
        if (response.ok) {
          const cache = await caches.open(CACHE_NAME);
          await cache.put(stableRequest, response.clone());
        }
        return response;
      }).catch(async () => {
        const cache = await caches.open(CACHE_NAME);
        return (await cache.match(stableRequest)) || new Response(
          "No hay datos MAPAS METEO CAM guardados para consultar sin conexión.",
          { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } }
        );
      })
    );
    return;
  }

  // CONTORNO OFICIAL: recurso estático, caché primero.
  if (url.pathname === boundaryURL.pathname) {
    event.respondWith(
      caches.open(CACHE_NAME).then(async cache => {
        const cached = await cache.match(boundaryRequest);
        if (cached) return cached;
        const response = await fetch(request);
        if (response.ok) await cache.put(boundaryRequest, response.clone());
        return response;
      })
    );
    return;
  }

  // NAVEGACIÓN: cada página conserva su propia copia.
  if (request.mode === "navigate") {
    let pageRequest = null;

    if (
      url.pathname === scopeURL.pathname ||
      url.pathname === indexURL.pathname
    ) {
      pageRequest = indexRequest;
    } else if (url.pathname === ensemblesURL.pathname) {
      pageRequest = ensemblesRequest;
    } else if (url.pathname === mapasURL.pathname) {
      pageRequest = mapasRequest;
    }

    event.respondWith(
      fetch(request).then(async response => {
        if (response.ok && pageRequest) {
          const cache = await caches.open(CACHE_NAME);
          await cache.put(pageRequest, response.clone());
        }

        return response;
      }).catch(async () => {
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

  // RESTO DE RECURSOS LOCALES: caché primero.
  event.respondWith(
    caches.open(CACHE_NAME).then(async cache => {
      const cached = await cache.match(request);

      if (cached) return cached;

      return fetch(request);
    })
  );
});
