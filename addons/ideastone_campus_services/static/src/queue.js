/** @odoo-module **/

export function queueKey(identity) {
    if (!identity || !identity.db || !Number.isInteger(identity.uid) || !Number.isInteger(identity.company)) {
        throw Error("A verified college identity is required.");
    }
    return `campus-attendance:${JSON.stringify([identity.db, identity.uid, identity.company])}`;
}

export function readQueue(storage, identity) {
    const raw = storage.getItem(queueKey(identity));
    if (!raw) return {};
    const saved = JSON.parse(raw);
    if (!saved || typeof saved !== "object" || Array.isArray(saved) || Object.keys(saved).length > 100) {
        throw Error("The saved attendance queue is invalid. Contact the college office before clearing it.");
    }
    for (const [id, sheet] of Object.entries(saved)) {
        if (!sheet || String(sheet.id) !== id || !Number.isInteger(sheet.id) || !sheet.version || !Array.isArray(sheet.rows)
            || sheet.rows.length > 1000 || sheet.rows.some(row => !Number.isInteger(row.id) || !["present", "absent", "late", "excused"].includes(row.status))) {
            throw Error("A saved roster is invalid. Contact the college office before clearing it.");
        }
    }
    return saved;
}

export function writeQueue(storage, identity, queue) {
    // Persist first. A storage/quota error must not be presented as a saved draft.
    const serialized = JSON.stringify(queue);
    readQueue({getItem: () => serialized}, identity);
    storage.setItem(queueKey(identity), serialized);
}

export function applySyncResult(queue, id, result) {
    if (result?.status === "submitted" && result.id === Number(id)) {
        const copy = {...queue};
        delete copy[id];
        return copy;
    }
    return queue; // Conflicts, failures and lost responses retain every local mark.
}
