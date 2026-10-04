/* Service worker — MB.pt (Mesa Brasileira PWA) */
const CACHE_NAME = "mb-pt-v3";
const PRECACHE = [
  "/",
  "/static/home/css/main.css?v=37",
  "/static/home/css/repertorio.css?v=5",
  "/static/home/js/main.js",
  "/static/home/js/repertorio.js?v=3",
  "/static/home/img/icon-192.png",
  "/static/home/img/icon-512.png",
  "/static/home/img/logo-mb-pt.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") {
    return;
  }

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  if (url.pathname.startsWith("/admin") || url.pathname.startsWith("/accounts")) {
    return;
  }

  // HTML: rede primeiro. Só guarda páginas 200 (o repertório fica disponível offline
  // depois da primeira visita autenticada).
  if (request.mode === "navigate" || (request.headers.get("accept") || "").includes("text/html")) {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok && !response.redirected && response.type === "basic") {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(() => caches.match(request).then((r) => r || caches.match("/")))
    );
    return;
  }

  // Static assets: cache first
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(request).then(
        (cached) =>
          cached ||
          fetch(request).then((response) => {
            if (response.ok) {
              const copy = response.clone();
              caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
            }
            return response;
          })
      )
    );
  }
});

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (_) {
    data = { body: event.data ? event.data.text() : "" };
  }

  const title = data.title || "Pedido de música";
  const options = {
    body: data.body || "Entrou um pedido na fila da roda.",
    icon: "/static/home/img/icon-192.png",
    badge: "/static/home/img/icon-192.png",
    lang: "pt",
    vibrate: [180, 80, 180],
    tag: data.tag || "pedido-musica",
    renotify: true,
    data: {
      url: data.url || "/pedir-musica/",
    },
  };

  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.url) || "/pedir-musica/";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if (client.url.includes("/pedir-musica") && "focus" in client) {
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(target);
      }
      return undefined;
    })
  );
});
