"use strict";

const CACHE_NAME = "meteo-radar-sanse-v5";
const APP_SHELL = [
  "./",
  "./index.html",
  "./ensembles.html",
  "./mapas-cam.html",
  "./manifest.webmanifest",
  "./icons/icon.svg",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
  "./data/mapas_cam_limite_oficial.geojson",
  "./data/mapas_cam.json",
  "./data/avisos_aemet_cam.json",
  "./data/ensemble.json"
];

const scopeURL = new URL(self.registration.scope);
const radarURL = new URL("./data/radar.json", scopeURL);
const ensembleURL = new URL("./data/ensemble.json", scopeURL);
const mapsURL = new URL("./data/mapas_cam.json", scopeURL);
const alertsURL = new URL("./data/avisos_aemet_cam.json", scopeURL);
const boundaryURL = new URL("./data/mapas_cam_limite_oficial.geojson", scopeURL);
const indexURL = new URL("./index.html", scopeURL);
const ensemblesPageURL = new URL("./ensembles.html", scopeURL);
const mapsPageURL = new URL("./mapas-cam.html", scopeURL);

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
        keys.filter(key => key.startsWith("meteo-radar-sanse-") && key !== CACHE_NAME)
          .map(key => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

async function networkFirst(request, stableURL, fallbackMessage) {
  const cache = await caches.open(CACHE_NAME);
  try {
    const response = await fetch(request);
    if (response.ok) await cache.put(stableURL, response.clone());
    return response;
  } catch (error) {
    const cached = await cache.match(stableURL);
    return cached || new Response(fallbackMessage, {
      status: 503,
      headers: { "Content-Type": "text/plain; charset=utf-8" }
    });
  }
}

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname === radarURL.pathname) {
    event.respondWith(networkFirst(
      request, radarURL,
      "No hay datos del radar guardados para consultar sin conexión."
    ));
    return;
  }

  if (
    url.pathname === ensembleURL.pathname ||
    url.pathname === mapsURL.pathname ||
    url.pathname === alertsURL.pathname
  ) {
    const stableURL = url.pathname === ensembleURL.pathname ? ensembleURL :
      (url.pathname === mapsURL.pathname ? mapsURL : alertsURL);
    event.respondWith(networkFirst(
      request, stableURL,
      "No hay datos meteorológicos guardados para consultar sin conexión."
    ));
    return;
  }

  if (url.pathname === boundaryURL.pathname) {
    event.respondWith(
      caches.open(CACHE_NAME).then(async cache => {
        const cached = await cache.match(boundaryURL);
        if (cached) return cached;
        const response = await fetch(request);
        if (response.ok) await cache.put(boundaryURL, response.clone());
        return response;
      })
    );
    return;
  }

  if (request.mode === "navigate") {
    const pageURL = (
      url.pathname === scopeURL.pathname || url.pathname === indexURL.pathname
    ) ? indexURL : (
      url.pathname === ensemblesPageURL.pathname ? ensemblesPageURL : (
        url.pathname === mapsPageURL.pathname ? mapsPageURL : null
      )
    );

    event.respondWith(
      fetch(request).then(async response => {
        if (response.ok && pageURL) {
          const cache = await caches.open(CACHE_NAME);
          await cache.put(pageURL, response.clone());
        }
        return response;
      }).catch(async () => {
        const cache = await caches.open(CACHE_NAME);
        const cached = pageURL ? await cache.match(pageURL) : null;
        return cached || new Response("Esta página no está disponible sin conexión.", {
          status: 503,
          headers: { "Content-Type": "text/plain; charset=utf-8" }
        });
      })
    );
    return;
  }

  event.respondWith(
    caches.open(CACHE_NAME).then(async cache => {
      const cached = await cache.match(request);
      return cached || fetch(request);
    })
  );
});
