/** @odoo-module **/
// Native browser APIs and Odoo Web Push: no notification or PWA dependency.
function startCampusMobile() {
    const root = document.querySelector('[data-campus-mobile]');
    if (!root || !('serviceWorker' in navigator)) return;
    let deferredInstall;
    const status = document.getElementById('campus-mobile-status');
    const show = message => { if (status) status.textContent = message; };
    const install = document.getElementById('campus-install');
    window.addEventListener('beforeinstallprompt', event => {
        event.preventDefault();
        deferredInstall = event;
        if (install) install.hidden = false;
    });
    install?.addEventListener('click', async () => {
        if (!deferredInstall) return;
        await deferredInstall.prompt();
        deferredInstall = null;
        install.hidden = true;
    });
    const registration = navigator.serviceWorker.register('/my/campus/mobile-worker.js', {scope: '/my/campus/'});
    registration.catch(() => show('Install and notifications require HTTPS or localhost and browser support.'));
    document.getElementById('campus-enable-push')?.addEventListener('click', async event => {
        event.preventDefault();
        try {
            if (!('PushManager' in window) || !('Notification' in window)) throw Error('This browser does not support push notifications.');
            if (await Notification.requestPermission() !== 'granted') throw Error('Notifications are disabled in this browser. You can still read your campus inbox.');
            await registration;
            const ready = await navigator.serviceWorker.ready;
            const key = root.dataset.vapid;
            const padding = '='.repeat((4 - key.length % 4) % 4);
            const decoded = atob((key + padding).replace(/-/g, '+').replace(/_/g, '/'));
            const publicKey = Uint8Array.from(decoded, character => character.charCodeAt(0));
            const subscription = await ready.pushManager.getSubscription() || await ready.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: publicKey});
            const form = document.getElementById('campus-push-form');
            form.querySelector('[name=subscription]').value = JSON.stringify(subscription.toJSON());
            form.submit();
        } catch (error) {
            show(error.message || 'Notifications could not be enabled.');
        }
    });
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', startCampusMobile);
else startCampusMobile();
