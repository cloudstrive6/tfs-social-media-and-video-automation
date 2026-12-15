/* Loads a built scene page in the engine's own browser and prints what the page says about itself, as one JSON line:
   {"ok": true} once the page has built its film, or {"ok": false, "error": "..."} with the reason.
   The browser is given the page's files straight from its folder. No web server is started and no request leaves this
   machine: anything that is not a file of the page is refused.
   Usage: node scenes_confirm.mjs <browser file> <page folder> */
import { readFile } from "node:fs/promises";
import path from "node:path";
import puppeteer from "puppeteer-core";

const [, , chrome, folder] = process.argv;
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
} catch (e) {
  said = { ok: false, error: String((e && e.message) || e) };
} finally {
  await Promise.race([browser.close(), new Promise((done) => setTimeout(done, 10000))]);
}
console.log(JSON.stringify(said));
process.exit(0);
