const CACHE_NAME = 'professors-vet-care-v7';
const WAITING = '/static/opening.html';
const APP_SHELL = ['/', WAITING, '/static/manifest.json', '/static/images/logo.png', '/static/images/mark.png', '/static/images/mark-dark.png', '/static/images/app-192.png'];

self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME)
            .then((cache) => cache.addAll(APP_SHELL))
            .then(() => self.skipWaiting())
    );
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys()
            .then((cacheNames) => Promise.all(
                cacheNames
                    .filter((cacheName) => cacheName !== CACHE_NAME)
                    .map((cacheName) => caches.delete(cacheName))
            ))
            .then(() => self.clients.claim())
    );
});

// While the server wakes up, the host answers with a black page of its own. Pages of the clinic carry X-Clinic.
// (Redirects and files have no readable header or are not HTML, so they pass.)
const isHostPage = (response) => response.type === 'basic' && !response.headers.has('X-Clinic')
    && (response.headers.get('Content-Type') || '').startsWith('text/html');
const waitingPage = (response) => caches.match(WAITING).then((page) => page || response);

self.addEventListener('fetch', (event) => {
    if (event.request.method !== 'GET') {
        return;
    }

    // Only files under /static/ and public pages may be cached. Prices, free times,
    // accounts and the staff panel must always come from the server.
    const url = new URL(event.request.url);
    const isStatic = url.origin === self.location.origin && url.pathname.startsWith('/static/');
    const isPublicPage = event.request.mode === 'navigate'
        && !/^\/(manage|admin|accounts|api|media|shop\/(cart|checkout|order)|appointments|community|messages|results|slip)\//.test(url.pathname);
    if (!isStatic && !isPublicPage) {
        // Private pages are never kept on the device, only the host's page is replaced.
        if (event.request.mode === 'navigate' && url.origin === self.location.origin) {
            event.respondWith(fetch(event.request).then((response) => isHostPage(response) ? waitingPage(response) : response));
        }
        return;
    }

    if (event.request.mode === 'navigate') {
        event.respondWith(
            fetch(event.request)
                .then((response) => {
                    if (isHostPage(response)) return waitingPage(response);
                    // Pages of someone who is logged in say no-store, so their name never stays on the device.
                    if (response.ok && !(response.headers.get('Cache-Control') || '').includes('no-store')) {
                        const responseCopy = response.clone();
                        caches.open(CACHE_NAME).then((cache) => cache.put(event.request, responseCopy));
                    }
                    return response;
                })
                .catch(() => caches.match(event.request).then((cachedResponse) => cachedResponse || caches.match('/')))
        );
        return;
    }

    event.respondWith(
        caches.match(event.request).then((cachedResponse) => {
            // The saved file opens at once; the new one is fetched meanwhile and used next time.
            const fresh = fetch(event.request).then((response) => {
                if (!response || response.status !== 200 || response.type === 'opaque' || isHostPage(response)) {
                    return response;
                }

                const responseCopy = response.clone();
                caches.open(CACHE_NAME).then((cache) => cache.put(event.request, responseCopy));
                return response;
            });
            if (!cachedResponse) return fresh;
            event.waitUntil(fresh.catch(() => {}));
            return cachedResponse;
        })
    );
});
