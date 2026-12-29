/* A separate student scope. Never cache authenticated HTML, API replies or files. */
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
    if (event.request.mode !== 'navigate' || event.request.method !== 'GET') return;
    event.respondWith(fetch(event.request).catch(() => new Response(
        '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Campus offline</title><main style="font:18px system-ui;max-width:34rem;margin:15vh auto;padding:24px"><h1>You are offline</h1><p>Connect to the internet to view your private campus records.</p><p>Saved offline attendance remains available in the separate faculty attendance screen.</p><button onclick="location.reload()">Try again</button></main></html>',
        {headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}}
    )));
});
self.addEventListener('push', event => {
    // Keep even unexpected provider payloads out of the device lock screen.
    event.waitUntil(self.registration.showNotification('Ideastone Campus', {
        body: 'A new campus notice is available. Sign in to view it.',
        icon: '/ideastone_campus/static/src/img/icons/android-chrome-192x192.png',
        tag: 'campus-inbox', data: {url: '/my/campus/growth'}
    }));
});
self.addEventListener('notificationclick', event => {
    event.notification.close();
    event.waitUntil(self.clients.openWindow('/my/campus/growth'));
});
