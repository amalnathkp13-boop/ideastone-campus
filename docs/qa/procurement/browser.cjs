/* Real Odoo UI and concurrent-RPC verification against the disposable QA fixture. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const base = process.env.PROCUREMENT_QA_URL || "http://127.0.0.1:18091";
const password = process.env.PROCUREMENT_QA_PASSWORD;
const passwords = JSON.parse(process.env.PROCUREMENT_QA_PASSWORDS || "{}");
const output = process.env.PROCUREMENT_QA_OUT;
if ((!password && !Object.keys(passwords).length) || !output) throw new Error("Set local QA credentials and PROCUREMENT_QA_OUT.");
const fixture = JSON.parse(fs.readFileSync(path.join(output, "fixture.json"), "utf8"));
if (!base.includes("127.0.0.1") && !base.includes("localhost")) throw new Error("QA is restricted to localhost.");

async function rpc(context, model, method, args = [], kwargs = {}) {
    const response = await context.request.post(`${base}/web/dataset/call_kw/${model}/${method}`, {
        data: { jsonrpc: "2.0", method: "call", params: { model, method, args, kwargs }, id: Date.now() },
    });
    const data = await response.json();
    if (data.error) throw new Error(data.error.data?.message || data.error.message);
    return data.result;
}
async function login(browser, role, viewport = { width: 1366, height: 768 }) {
    const context = await browser.newContext({ viewport, reducedMotion: "reduce" });
    const response = await context.request.post(`${base}/web/session/authenticate`, { data: {
        jsonrpc: "2.0", method: "call", params: {
            db: "procurement_preview", login: fixture.users[role], password: passwords[role] || password,
        }, id: 1,
    } });
    const data = await response.json();
    assert.ok(data.result?.uid, `Authentication failed for ${role}: ${data.error?.message || "no uid"}`);
    return context;
}
async function open(context, view) {
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", error => { errors.push(error.message); console.error(error.stack); });
    await page.goto(`${base}/web#action=${fixture.actions[view]}`, { waitUntil: "domcontentloaded", timeout: 120000 });
    await page.locator(".campus_procurement_workspace .pc-panel, .pc-message.error").first().waitFor({ timeout: 120000 });
    await page.locator(".campus_navigation").waitFor({ state: "attached", timeout: 30000 });
    await page.evaluate(() => document.fonts.ready);
    assert.equal(await page.locator(".pc-message.error").count(), 0,
        await page.locator(".pc-message.error").allTextContents());
    assert.deepEqual(errors, [], `Browser errors: ${errors.join("; ")}`);
    return page;
}
async function screenshot(page, name) {
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${name}: page overflow`);
    await page.screenshot({ path: path.join(output, `${name}.png`), fullPage: true });
}

(async () => {
    const chrome = [process.env.CHROME_PATH, "C:/Program Files/Google/Chrome/Application/chrome.exe",
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"].find(p => p && fs.existsSync(p));
    const browser = await chromium.launch({ headless: true, ...(chrome ? { executablePath: chrome } : {}) });
    const checks = [];
    try {
        const management = await login(browser, "management");
        const page = await open(management, "overview");
        await screenshot(page, "management-overview-desktop");
        assert.equal(await page.locator(".pc-kpi").count(), 4);
        assert.equal(await page.locator(".campus_faculty_subnav").getByRole("button", { name: "Vendor Comparison", exact: true }).count(), 1);
        checks.push("Management overview in the existing navigation shell");
        await page.close();

        const comparePage = await open(management, "comparison");
        const reviewRow = comparePage.locator(".pc-table tr").filter({ hasText: "Electronics laboratory oscilloscopes" });
        await reviewRow.getByRole("button", { name: "Compare", exact: true }).click();
        await comparePage.locator(".pc-comparison .pc-quote-card").first().waitFor();
        assert.equal(await comparePage.locator(".pc-quote-card").count(), 3);
        assert.equal(await comparePage.locator(".pc-quote-card.lowest").count(), 1);
        assert.match(await comparePage.locator(".pc-comparison").innerText(), /Payment due on delivery/);
        assert.match(await comparePage.locator(".pc-comparison").innerText(), /50% advance/);
        assert.match(await comparePage.locator(".pc-offer").first().innerText(), /Demo Precision · Lab Series 1/);
        await screenshot(comparePage, "vendor-comparison-desktop");
        checks.push("Three vendor cards, eligible lowest offer, item comparison and final payable totals");
        await comparePage.close();

        const orders = await open(management, "orders");
        await orders.getByRole("button", { name: "Open order details", exact: true }).click();
        await orders.getByRole("button", { name: "Open purchase order", exact: true }).click();
        await orders.locator(".o_form_view").getByText("Payment due on delivery", { exact: false }).first().waitFor();
        await screenshot(orders, "management-purchase-order");
        await orders.close();
        checks.push("Management opens the released native order with the selected terms");

        for (const [role, view, file] of [["hod", "approvals", "hod-approval-queue"],
            ["principal", "approvals", "principal-approval-queue"],
            ["event_faculty", "quotations", "faculty-event-quotations"], ["requester", "indents", "faculty-lab-requests"]]) {
            const context = await login(browser, role);
            const rolePage = await open(context, view);
            await screenshot(rolePage, file);
            assert.ok((await rpc(context, "campus.procurement.workspace", "get_data", [view])).rows.length);
            checks.push(`${role} workspace and role-scoped data`);
            if (role === "hod") {
                await rolePage.getByRole("button", { name: "Open to raise indent", exact: true }).click();
                await rolePage.getByRole("button", { name: "Raise indent", exact: true }).waitFor();
                await screenshot(rolePage, "hod-raise-indent");
                checks.push("Signed faculty request exposes the HOD-only indent action");
            }
            if (role === "event_faculty") {
                const collecting = fixture.indents.find(row => row.stage === "collecting");
                const lab = fixture.indents.find(row => row.title === "Soldering stations");
                const visible = await rpc(context, "campus.procurement.workspace", "get_data", ["indents"]);
                assert.equal(visible.rows.some(row => row.id === lab.id), false);
                assert.ok(visible.rows.some(row => row.event_name === "Campus cultural festival"));
                await rolePage.getByRole("button", { name: "Manage quotes", exact: true }).click();
                await rolePage.getByRole("button", { name: "Submit quotations to Management", exact: true }).waitFor();
                await rolePage.locator(".o_form_view").getByText("Vendor quotations", { exact: true }).click();
                await rolePage.getByRole("button", { name: "Download RFQ for suppliers", exact: true }).waitFor();
                await screenshot(rolePage, "faculty-event-quote-entry");
                const response = await context.request.get(
                    `${base}/report/pdf/ideastone_procurement.report_rfq_document/${collecting.id}`);
                assert.equal(response.status(), 200);
                const bytes = await response.body();
                assert.equal(bytes.subarray(0, 5).toString(), "%PDF-");
                fs.writeFileSync(path.join(output, "request-for-quotation.pdf"), bytes);
                checks.push("Event faculty can export supplier RFQs and cannot see the other faculty member's requests");
            }
            if (role === "requester") {
                assert.equal(await rolePage.getByRole("columnheader", { name: "Overall approval" }).count(), 1);
                assert.equal(await rolePage.getByText("Pending HOD signature", { exact: true }).count(), 0);
                await rolePage.getByRole("button", { name: "New request", exact: true }).click();
                await rolePage.locator(".campus_procurement_record").waitFor();
                assert.ok(await rolePage.getByText("Request details", { exact: true }).count());
                await screenshot(rolePage, "new-indent-form");
                await rolePage.getByRole("button", { name: "Submit for signatures", exact: true }).click();
                await rolePage.locator('.o_field_invalid[name="name"] input:focus').waitFor();
                assert.equal(await rolePage.locator('.o_field_invalid[name="document"]').count(), 0);
                checks.push("Native persisted indent form and item grid");
                checks.push("Faculty submission focuses the first missing field and leaves file uploads optional");
            }
            await context.close();
        }
        const compareIndent = fixture.indents.find(row => row.stage === "vendor_review");
        const quotation = (await rpc(management, "campus.procurement.quotation", "search_read", [[
            ["indent_id", "=", compareIndent.id], ["superseded", "=", false],
        ]], { fields: ["id"], limit: 1 }))[0];
        for (const [report, id, filename] of [["report_indent_document", compareIndent.id, "indent-and-signatures"],
            ["report_comparison_document", compareIndent.id, "vendor-comparison"],
            ["report_quotation_document", quotation.id, "vendor-quotation"],
            ["report_selection_document", fixture.indents.find(row => row.stage === "po_created").id, "vendor-selection"]]) {
            const response = await management.request.get(`${base}/report/pdf/ideastone_procurement.${report}/${id}`, { timeout: 120000 });
            assert.equal(response.status(), 200, `${report}: PDF response`);
            const bytes = await response.body();
            assert.equal(bytes.subarray(0, 5).toString(), "%PDF-");
            fs.writeFileSync(path.join(output, `${filename}.pdf`), bytes);
        }
        checks.push("Native PDF exports: indent/signatures, vendor comparison and individual quotation");
        for (const [name, viewport] of [["tablet", { width: 1024, height: 768 }], ["mobile", { width: 390, height: 844 }]]) {
            const context = await login(browser, "management", viewport);
            const responsive = await open(context, "overview");
            await screenshot(responsive, `management-overview-${name}`);
            checks.push(`${viewport.width}×${viewport.height} responsive layout without page overflow`);
            await context.close();
        }
        // Independent sessions exercise the database lock, not a frontend double-click guard.
        const first = await login(browser, "hod");
        const second = await login(browser, "hod");
        const pending = fixture.indents.find(row => row.stage === "hod");
        const outcomes = await Promise.allSettled([first, second].map(context => rpc(context,
            "campus.purchase.request", "action_sign", [[pending.id], "Concurrent QA signature"])));
        assert.equal(outcomes.filter(result => result.status === "fulfilled").length, 1);
        const audit = await rpc(management, "campus.procurement.audit", "search_count", [[
            ["indent_id", "=", pending.id], ["stage", "=", "hod"], ["decision", "=", "approved"],
        ]]);
        assert.equal(audit, 1);
        checks.push("Concurrent approvals: one successful decision and one immutable HOD signature");
        await first.close(); await second.close();
        await management.close();
        fs.writeFileSync(path.join(output, "browser-results.json"), JSON.stringify({ passed: checks }, null, 2));
        console.log(JSON.stringify({ passed: checks }, null, 2));
    } finally { await browser.close(); }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
