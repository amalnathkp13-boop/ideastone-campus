/* Wheel and real touch-gesture regression: no workflow decisions are changed. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const folder = process.env.PROCUREMENT_QA_OUT;
const passwords = JSON.parse(process.env.PROCUREMENT_QA_PASSWORDS || "{}");
const password = passwords.management || process.env.PROCUREMENT_QA_PASSWORD;
if (!folder || !password) throw new Error("Set the local procurement QA output and password environment variables.");
const fixture = JSON.parse(fs.readFileSync(path.join(folder, "fixture.json"), "utf8"));
const base = new URL(fixture.url).origin;

async function context(browser, viewport, touch = false) {
    const ctx = await browser.newContext({ viewport, hasTouch: touch, isMobile: touch, reducedMotion: "reduce" });
    const response = await ctx.request.post(`${base}/web/session/authenticate`, { data: {
        jsonrpc: "2.0", method: "call", params: { db: "procurement_preview", login: fixture.users.management, password }, id: 1,
    } });
    assert.ok((await response.json()).result?.uid);
    return ctx;
}
async function open(ctx, tab) {
    const page = await ctx.newPage();
    await page.goto(`${base}/web#action=${fixture.actions[tab]}`, { waitUntil: "domcontentloaded" });
    await page.locator(".pc-panel").first().waitFor();
    const size = await page.locator(".campus_procurement_workspace").evaluate(el => ({
        height: el.clientHeight, parent: el.parentElement.clientHeight, content: el.scrollHeight,
    }));
    assert.ok(Math.abs(size.height - size.parent) <= 2, `${tab}: workspace must fit its ERP parent`);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${tab}: horizontal page overflow`);
    return page;
}
async function wheel(page) {
    const root = page.locator(".campus_procurement_workspace");
    const overflowing = await root.evaluate(el => el.scrollHeight > el.clientHeight + 1);
    if (!overflowing) return "fits viewport";
    const box = await root.boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.wheel(0, 10000);
    await page.waitForFunction(() => { const el = document.querySelector(".campus_procurement_workspace");
        return el.scrollTop > 0 && el.scrollTop + el.clientHeight >= el.scrollHeight - 2; });
    const visibleFooter = await page.locator(".pc-footer").evaluate(el => el.getBoundingClientRect().bottom <= innerHeight + 1);
    assert.ok(visibleFooter, "Wheel scrolling must reach the visible footer");
    await page.mouse.wheel(0, -10000);
    await page.waitForFunction(() => document.querySelector(".campus_procurement_workspace").scrollTop <= 1);
    return "wheel reaches bottom and returns to top";
}

(async () => {
    const chrome = [process.env.CHROME_PATH, "C:/Program Files/Google/Chrome/Application/chrome.exe",
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"].find(p => p && fs.existsSync(p));
    const browser = await chromium.launch({ headless: true, ...(chrome ? { executablePath: chrome } : {}) });
    const passed = [];
    try {
        const desktop = await context(browser, { width: 1366, height: 768 });
        for (const tab of Object.keys(fixture.actions)) {
            const page = await open(desktop, tab);
            passed.push(`${tab}: ${await wheel(page)}`);
            await page.close();
        }
        await desktop.close();
        const mobile = await context(browser, { width: 390, height: 844 }, true);
        const page = await open(mobile, "indents");
        const box = await page.locator(".campus_procurement_workspace").boundingBox();
        const client = await mobile.newCDPSession(page);
        const x = Math.round(box.x + box.width / 2);
        const start = Math.round(Math.min(box.y + box.height - 50, 780));
        const end = Math.round(box.y + 80);
        await client.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y: start }] });
        for (let step = 1; step <= 12; step++) {
            await client.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x,
                y: Math.round(start + (end - start) * step / 12) }] });
            await page.waitForTimeout(16);
        }
        await client.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
        await page.waitForFunction(() => document.querySelector(".campus_procurement_workspace").scrollTop > 50);
        await page.screenshot({ path: path.join(folder, "mobile-touch-scroll.png") });
        passed.push("390×844: touch swipe scrolls the workspace");
        await mobile.close();
        fs.writeFileSync(path.join(folder, "scroll-results.json"), JSON.stringify({ passed }, null, 2));
        console.log(JSON.stringify({ passed }, null, 2));
    } finally { await browser.close(); }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
