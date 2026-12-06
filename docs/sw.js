// Service worker de Compta-CI : coquille de l'application disponible hors connexion.
// Les appels a l'API (Render) et a l'authentification (Supabase) ne passent jamais par le cache.
const VERSION = "compta-ci-v10";
const COQUILLE = [
  "./", "index.html", "app.js", "rh.js", "gestion.js", "pro.css", "config.js", "manifest.webmanifest",
  "icones/icone-192.png", "icones/icone-512.png", "icones/icone-maskable-512.png",
  "icones/apple-touch-icon.png", "icones/favicon-32.png"
];

self.addEventListener("install", ev => {
  ev.waitUntil(caches.open(VERSION).then(c => c.addAll(COQUILLE.map(u => new Request(u, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", ev => {
  ev.waitUntil(caches.keys().then(cles => Promise.all(cles.filter(k => k !== VERSION).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});

const memeOrigine = url => url.origin === self.location.origin;

// Reseau d'abord (le code a jour passe toujours), cache en secours si hors connexion.
async function reseauPuisCache(req, secours) {
  try {
    // "no-cache" force la verification aupres du serveur : GitHub Pages garde 10 minutes en cache HTTP, ce qui retarderait les mises a jour.
    const rep = await fetch(req.url, { cache: "no-cache", credentials: "same-origin" });
    if (rep && rep.ok) { const c = await caches.open(VERSION); c.put(req, rep.clone()); }
    return rep;
  } catch (e) {
    const en = await caches.match(req, { ignoreSearch: true });
    if (en) return en;
    if (secours) { const s = await caches.match(secours); if (s) return s; }
    return new Response("Hors connexion", { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
  }
}

// Bibliotheque de connexion (esm.sh) : cache d'abord, mise a jour en arriere-plan.
async function cacheEtMiseAJour(req) {
  const c = await caches.open(VERSION);
  const en = await c.match(req);
  const maj = fetch(req).then(rep => { if (rep && rep.ok) c.put(req, rep.clone()); return rep; }).catch(() => null);
  return en || (await maj) || new Response("Hors connexion", { status: 503 });
}

self.addEventListener("fetch", ev => {
  const req = ev.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  // Les appels au moteur ne passent jamais par le cache (version installee : le moteur est sur la meme adresse).
  if (memeOrigine(url) && url.pathname.includes("/v1/")) return;
  if (memeOrigine(url)) {
    ev.respondWith(reseauPuisCache(req, req.mode === "navigate" ? "index.html" : null));
  } else if (url.hostname === "esm.sh") {
    ev.respondWith(cacheEtMiseAJour(req));
  }
});
