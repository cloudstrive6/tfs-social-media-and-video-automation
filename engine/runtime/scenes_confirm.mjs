/* Loads a built scene page in the engine's own browser and prints what the page says about itself, as one JSON line:
   {"ok": true, "format": "vertical"} once the page has built its film (with the format it was laid out in), or
   {"ok": false, "error": "..."} with the reason. The browser window is the size of the page's own frame.
   The browser is given the page's files straight from its folder. No web server is started and no request leaves this
   machine: anything that is not a file of the page is refused.
   With a third word, `edges`, a page that built is also played through, and the line gains how far its boxes
   reach: {"left": .., "right": .., "widest": ".."} are the lowest left edge and the highest right edge, in page
   pixels, of anything at least half shown inside a scene, and of the caption plates, at any sampled time (twenty a second), and the words of
   the boxes that reached furthest (`widest` to the right, `leftmost` to the left). The same up and down: `top`,
   `bottom`, `highest`, `lowest`. The boxes of the scenes alone reach down to `boxes_bottom` (`boxes_lowest`), and the
   caption plates span `caps_left` to `caps_right` and `caps_top` to `caps_bottom`, so a test can hold each against
   the caption band. The drawings (svg) are left out: only boxes can carry words.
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
  const sized = /data-width="(\d+)" data-height="(\d+)"/.exec(await readFile(path.join(root, "index.html"), "utf8"));
  await page.setViewport({ width: sized ? +sized[1] : 1080, height: sized ? +sized[2] : 1920 });
  await page.goto(HOME + "index.html", { waitUntil: "load", timeout: 60000 });
  await page.waitForFunction(() => document.documentElement.dataset.scenes || document.documentElement.dataset.scenesError,
    { timeout: 60000 }).catch(() => {});
  said = await page.evaluate(() => ({ ok: document.documentElement.dataset.scenes === "ok", error: document.documentElement.dataset.scenesError || "",
    format: (window.SPEC && window.SPEC.format) || "vertical" }));
  if (!said.ok && !said.error) said.error = errors.join(" | ") || "its script never finished";
  if (said.ok && extra === "edges") Object.assign(said, await page.evaluate(() => {
    const tl = window.__film.tl, total = tl.duration(), W = innerWidth, H = innerHeight;
    const found = { left: W, right: 0, widest: "", leftmost: "", top: H, bottom: 0, highest: "", lowest: "",
      boxes_bottom: 0, boxes_lowest: "", caps_left: W, caps_right: 0, caps_top: H, caps_bottom: 0 };
    const shown = (node) => {
      let seen = 1;
      for (let n = node; n && n.id !== "stage"; n = n.parentElement) {
        const css = getComputedStyle(n);
        if (css.visibility !== "visible" || css.display === "none") return false;
        seen *= +css.opacity;
      }
      return seen >= 0.5;
    };
    const said = (t, node) => t.toFixed(2) + " s: " + (node.textContent || node.className).slice(0, 60);
    for (let k = 0; k * 0.05 <= total; k++) {
      const t = Math.min(k * 0.05, total);
      tl.time(t);
      document.querySelectorAll(".in *, #caps span").forEach((node) => {
        if (!(node instanceof HTMLElement) || !shown(node)) return;
        const r = node.getBoundingClientRect();
        if (r.width < 1 || r.height < 1) return;
        if (r.left < found.left) { found.left = r.left; found.leftmost = said(t, node); }
        if (r.right > found.right) { found.right = r.right; found.widest = said(t, node); }
        if (r.top < found.top) { found.top = r.top; found.highest = said(t, node); }
        if (r.bottom > found.bottom) { found.bottom = r.bottom; found.lowest = said(t, node); }
        if (!node.closest("#caps")) {
          if (r.bottom > found.boxes_bottom) { found.boxes_bottom = r.bottom; found.boxes_lowest = said(t, node); }
          return;
        }
        found.caps_left = Math.min(found.caps_left, r.left); found.caps_right = Math.max(found.caps_right, r.right);
        found.caps_top = Math.min(found.caps_top, r.top); found.caps_bottom = Math.max(found.caps_bottom, r.bottom);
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
