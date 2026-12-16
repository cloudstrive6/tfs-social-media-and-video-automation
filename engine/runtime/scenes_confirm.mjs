/* Loads a built scene page in the engine's own browser and prints what the page says about itself, as one JSON line:
   {"ok": true} once the page has built its film, or {"ok": false, "error": "..."} with the reason.
   The browser is given the page's files straight from its folder. No web server is started and no request leaves this
   machine: anything that is not a file of the page is refused.
   With a third word, `edges`, a page that built is also played through, and the line gains how far its boxes
   reach: {"left": .., "right": .., "widest": ".."} are the lowest left edge and the highest right edge, in page
   pixels, of anything fully shown inside a scene at any sampled time, and the words of the box that reached furthest
   right. The drawings (svg) are left out: only boxes can carry words.
   Usage: node scenes_confirm.mjs <browser file> <page folder> [edges] */
import { readFile } from "node:fs/promises";
import path from "node:path";
import puppeteer from "puppeteer-core";

const [, , chrome, folder, extra] = process.argv;
const HOME = "http://scenes.invalid/";
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".ttf": "font/ttf", ".png": "image/png" };
const root = path.resolve(folder);
const give = async (request) => {
  const url = request.url();
  const name = url.startsWith(HOME) ? decodeURIComponent(new URL(url).pathname.slice(1)) : "";
  const file = path.resolve(root, name);
  const type = TYPES[path.extname(file)];
  if (!name || !type || path.dirname(file) !== root) return request.abort();
  try {
    return await request.respond({ status: 200, contentType: type, body: await readFile(file) });
  } catch {
    return request.abort();
  }
};

setTimeout(() => { console.log(JSON.stringify({ ok: false, error: "the check took too long" })); process.exit(2); }, 150000).unref();
const browser = await puppeteer.launch({
  executablePath: chrome, headless: "shell",
  args: ["--no-sandbox", "--hide-scrollbars", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
let said = { ok: false, error: "the page never loaded" };
try {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String((e && e.message) || e)));
  await page.setRequestInterception(true);
  page.on("request", give);
  await page.setViewport({ width: 1080, height: 1920 });
  await page.goto(HOME + "index.html", { waitUntil: "load", timeout: 60000 });
  await page.waitForFunction(() => document.documentElement.dataset.scenes || document.documentElement.dataset.scenesError,
    { timeout: 60000 }).catch(() => {});
  said = await page.evaluate(() => ({ ok: document.documentElement.dataset.scenes === "ok", error: document.documentElement.dataset.scenesError || "" }));
  if (!said.ok && !said.error) said.error = errors.join(" | ") || "its script never finished";
  if (said.ok && extra === "edges") Object.assign(said, await page.evaluate(() => {
    const tl = window.__film.tl, total = tl.duration(), found = { left: 1080, right: 0, widest: "" };
    const shown = (node) => {
      for (let n = node; n && n.id !== "stage"; n = n.parentElement) {
        const css = getComputedStyle(n);
        if (css.visibility !== "visible" || +css.opacity < 0.999 || css.display === "none") return false;
      }
      return true;
    };
    for (let t = 0; t <= total; t += 0.1) {
      tl.time(Math.min(t, total));
      document.querySelectorAll(".in *").forEach((node) => {
        if (!(node instanceof HTMLElement) || !shown(node)) return;
        const r = node.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) return;
        found.left = Math.min(found.left, r.left);
        if (r.right > found.right) { found.right = r.right; found.widest = t.toFixed(1) + " s: " + (node.textContent || node.className).slice(0, 60); }
      });
    }
    return found;
  }));
} catch (e) {
  said = { ok: false, error: String((e && e.message) || e) };
} finally {
  await Promise.race([browser.close(), new Promise((done) => setTimeout(done, 10000))]);
}
console.log(JSON.stringify(said));
process.exit(0);
