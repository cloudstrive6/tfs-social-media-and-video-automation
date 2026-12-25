// Draws a Night City Diorama page frame by frame on the processor alone (no graphics card), with several browsers at once.
//   node render.mjs <browser> <project folder> <job.json>
// job: {"mode":"video","out":"picture.mp4","fps":60,"workers":4}            every frame of the page's own length
//      {"mode":"stills","at":[0.5,3],"out":"folder"}                         one JPEG a time, and what the page says of its layout
//      {"mode":"speed","every":40,"workers":4,"query":"shadow=2048"}         milliseconds a frame, nothing kept
// Prints one JSON line at the end. The page must set window.ready, window.DUR and window.renderAt(seconds): the same
// time always gives the same picture, so a part that fails is simply drawn again.
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import puppeteer from 'puppeteer-core';

const [browser, project, jobFile] = process.argv.slice(2);
const job = JSON.parse(fs.readFileSync(jobFile, 'utf8'));
const here = path.dirname(fileURLToPath(import.meta.url)), modules = path.resolve(here, '../../node_modules');
const root = path.resolve(project), W = job.width ?? 1080, H = job.height ?? 1920, fps = job.fps ?? 60, PART = 120, TRIES = 2;
const TYPES = {'.js': 'text/javascript', '.html': 'text/html', '.ttf': 'font/ttf', '.json': 'application/json', '.png': 'image/png', '.css': 'text/css'};
const ROOTS = {'/nm/': modules, '/city/': here, '/': root};
// the files are handed to the browser straight from the disk: no server and no network in between
const own = 'http://127.0.0.1/', address = `${own}index.html?${job.query ?? ''}`;
function give(r) {
  if (/^(data|blob):/.test(r.url())) return r.continue();
  if (!r.url().startsWith(own)) return r.abort();                                                                   // nothing outside this folder
  const url = decodeURIComponent(new URL(r.url()).pathname), at = Object.keys(ROOTS).find(k => url.startsWith(k)), file = path.resolve(ROOTS[at], url.slice(at.length));
  if (!file.startsWith(ROOTS[at] + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return r.respond({status: 404, body: ''});
  return r.respond({status: 200, contentType: TYPES[path.extname(file)] ?? 'application/octet-stream', body: fs.readFileSync(file)});
}

// a browser sometimes never finishes loading the page: give it one minute, then a fresh one, three times at most
async function open() { for (let n = 1; ; n++) try { return await openOnce(); } catch (e) { if (n >= 3 || !/timeout|timed out/i.test(String(e?.message))) throw e; console.error(`opened again: ${e.message}`); } }
async function openOnce() {
  const b = await puppeteer.launch({executablePath: browser, headless: true, protocolTimeout: 100000, args: ['--no-sandbox', '--use-gl=angle',
    '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--hide-scrollbars', '--mute-audio', '--disable-dev-shm-usage']});
  try {
    const p = await b.newPage(), faults = [];
    p.on('pageerror', e => faults.push(e.message)); p.on('requestfailed', r => faults.push('missing ' + r.url())); p.on('response', r => r.status() >= 400 && faults.push('missing ' + r.url()));
    await p.setRequestInterception(true); p.on('request', r => { give(r).catch(() => {}); });
    await p.setViewport({width: W, height: H}); await p.goto(address, {timeout: 60000});
    for (let i = 0; i < 600 && !faults.length; i++) { if (await p.evaluate('window.ready===true')) break; await new Promise(r => setTimeout(r, 200)); }
    if (faults.length || !(await p.evaluate('window.ready===true'))) throw Error('the page could not be built: ' + (faults.join('; ') || 'not ready in time'));
    p.faults = faults; return {b, p};
  } catch (e) { await shut(b); throw e; }
}
// closes a browser, and ends its process when it no longer answers
async function shut(b) { await Promise.race([b.close().catch(() => {}), new Promise(r => setTimeout(r, 8000))]); try { b.process()?.kill('SIGKILL'); } catch {} }
async function shot(p, t, quality) {
  await p.evaluate(t => window.renderAt(t), t);
  if (p.faults.length) throw Error(`at ${t.toFixed(2)} s: ${p.faults[0]}`);
  return p.screenshot({type: 'jpeg', quality});
}
async function part(p, n0, n1, out) {
  const ff = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'image2pipe', '-c:v', 'mjpeg', '-framerate', String(fps), '-i', '-', '-c:v', 'libx264',
    '-crf', '17', '-preset', 'veryfast', '-threads', '1', '-pix_fmt', 'yuv420p', '-color_range', 'tv', '-vf', 'scale=in_range=pc:out_range=tv', '-r', String(fps), out], {stdio: ['pipe', 'ignore', 'inherit']});
  const done = new Promise((ok, no) => { ff.on('close', c => c ? no(Error('ffmpeg ' + c)) : ok()); ff.on('error', no); ff.stdin.on('error', no); });
  done.catch(() => {});
  try { for (let i = n0; i < n1; i++) if (!ff.stdin.write(await shot(p, i / fps, 95))) await Promise.race([done, new Promise(r => ff.stdin.once('drain', r))]); }
  finally { ff.stdin.end(); }
  await done;
}
// each worker keeps one browser and takes the next piece of work; a piece that fails is tried again in a fresh browser
async function share(work, run) {
  let next = 0; const again = [];
  await Promise.all(Array.from({length: Math.min(job.workers ?? 1, work.length)}, async () => {
    let page = null;
    try {
      for (;;) {
        const w = again.pop() ?? work[next++]; if (!w) break;
        w.tries = (w.tries ?? 0) + 1;
        try { page ??= await open(); await run(page.p, w); }
        catch (e) { if (page) await shut(page.b); page = null; if (w.tries >= TRIES) throw e; again.push(w); console.error(`drawn again: ${e.message}`); }
      }
    } finally { if (page) await shut(page.b); }
  }));
}
let said, code = 0;
try {
  const one = await open(), length = await one.p.evaluate('window.DUR'), began = Date.now();
  if (job.mode === 'stills') {
    fs.mkdirSync(job.out, {recursive: true}); const layout = [];
    await one.b.close();
    await share(job.at.map((t, i) => ({t, i})), async (p, w) => {
      fs.writeFileSync(path.join(job.out, `still-${String(w.i).padStart(3, '0')}.jpg`), await shot(p, w.t, 92));
      const found = await p.evaluate(() => window.layoutCheck ? window.layoutCheck() : []); if (found.length) layout.push({t: w.t, found});
    });
    said = {ok: true, stills: job.at.length, layout: layout.sort((a, b) => a.t - b.t)};
  } else {
    await one.b.close(); const frames = Math.round(length * fps);
    if (job.mode === 'speed') {
      const every = job.every ?? 40, work = Array.from({length: Math.floor(frames / every)}, (_, i) => ({n: i * every}));
      let sum = 0; await share(work, async (p, w) => { const t = Date.now(); await shot(p, w.n / fps, 95); sum += Date.now() - t; });
      const wall = (Date.now() - began) / work.length;
      said = {ok: true, query: job.query, frames: work.length, workers: job.workers, ms_in_worker: Math.round(sum / work.length), ms_a_frame: Math.round(wall), minutes_for_all: +(wall * frames / 6e4).toFixed(1)};
    } else {
      const dir = path.dirname(path.resolve(job.out)), work = [];
      // `cuts` gives the frame each part ends on and a key for what it shows. A part whose key is already on disk is not drawn again.
      let from = 0; for (const c of job.cuts ?? []) { for (let n = from; n < c.end; n += PART) { const n1 = Math.min(c.end, n + PART); work.push({n0: n, n1, out: path.join(dir, `part-${c.key}-${n - from}.mp4`)}); } from = c.end; }
      for (let n = from; n < frames; n += PART) work.push({n0: n, n1: Math.min(frames, n + PART), out: path.join(dir, `part-end-${n}-${Date.now()}.mp4`)});
      const todo = work.filter(w => !fs.existsSync(w.out));
      await share(todo, async (p, w) => { const half = w.out.replace(/\.mp4$/, '.tmp.mp4'); await part(p, w.n0, w.n1, half); fs.renameSync(half, w.out); });
      const list = path.join(dir, 'parts.txt'); fs.writeFileSync(list, work.map(w => `file '${path.basename(w.out)}'`).join('\n') + '\n');
      await new Promise((ok, no) => spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', list, '-c', 'copy', path.resolve(job.out)], {stdio: ['ignore', 'ignore', 'inherit']}).on('close', c => c ? no(Error('joining the parts failed')) : ok()));
      const keep = new Set(work.map(w => path.basename(w.out))); for (const f of fs.readdirSync(dir)) if (/^part-.*\.mp4$/.test(f) && !keep.has(f)) fs.unlinkSync(path.join(dir, f)); fs.unlinkSync(list);
      said = {ok: true, frames, parts: work.length, drawn: todo.length, seconds: Math.round((Date.now() - began) / 1000), ms_a_frame: Math.round((Date.now() - began) / frames)};
    }
  }
} catch (e) { said = {ok: false, error: String(e?.message ?? e).slice(0, 900)}; code = 1; }
console.log(JSON.stringify(said)); process.exit(code);
