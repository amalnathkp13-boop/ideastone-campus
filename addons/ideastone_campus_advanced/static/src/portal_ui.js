/** @odoo-module **/
// Add local error text while preserving native validation and server guards.
function startCampusFormHints() {
    const root = document.querySelector('.campus_development_workspace');
    if (!root) return;
    let serial = 0;
    root.addEventListener('invalid', event => {
        const field = event.target;
        if (!(field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement || field instanceof HTMLSelectElement)) return;
        let message = document.getElementById(field.dataset.errorHint || '');
        if (!message) {
            message = document.createElement('span');
            message.id = `campus-field-error-${++serial}`;
            message.className = 'development_field_error';
            field.dataset.errorHint = message.id;
            field.insertAdjacentElement('afterend', message);
            const existing = field.getAttribute('aria-describedby');
            field.setAttribute('aria-describedby', [existing, message.id].filter(Boolean).join(' '));
        }
        field.setAttribute('aria-invalid', 'true');
        message.textContent = field.validationMessage;
    }, true);
    root.addEventListener('input', event => {
        const field = event.target;
        if (!field.dataset?.errorHint) return;
        const message = document.getElementById(field.dataset.errorHint);
        if (field.validity.valid) {
            field.removeAttribute('aria-invalid');
            if (message) message.textContent = '';
        } else if (message) message.textContent = field.validationMessage;
    });
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', startCampusFormHints);
else startCampusFormHints();
