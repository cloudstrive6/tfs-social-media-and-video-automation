// Plays a checked plan (window.SPEC) in the Night City Diorama look. Every camera distance is worked out from the object being shown, so
// it always fills the same part of the screen and is never cropped; captions, labels and the source line each have a band of their own.
import * as T from 'three';
import {EffectComposer} from 'three/addons/postprocessing/EffectComposer.js';
import {RenderPass} from 'three/addons/postprocessing/RenderPass.js';
import {UnrealBloomPass} from 'three/addons/postprocessing/UnrealBloomPass.js';
import {OutputPass} from 'three/addons/postprocessing/OutputPass.js';
import * as K from './kit.js';
import * as P from './places.js';
import {PROPS, mark} from './props.js';
import * as B from './buildings.js';
const S = window.SPEC, W = 1080, H = 1920, {clamp, lerp, ss, pop} = K, $ = s => document.querySelector(s);
await document.fonts.load('800 60px M'); await $('#tfs img').decode();
const R = new T.WebGLRenderer({antialias: false, preserveDrawingBuffer: true}); R.setSize(W, H); R.shadowMap.enabled = true; R.shadowMap.type = T.PCFShadowMap; R.toneMapping = T.ACESFilmicToneMapping; R.toneMappingExposure = 1.25; document.body.prepend(R.domElement);
const cam = new T.PerspectiveCamera(40, W / H, .1, 600);
// what each camera move does: turn, height and distance, from its start to its end. Distance 1 = the object fills its band.
const MOVES = {push: [-14, -5, 13, 10, 1.5, 1.02], orbit: [-30, 16, 15, 12, 1.16, 1.06], low: [12, 3, 4, 6, 1.3, 1.04], top: [8, -2, 46, 38, 1.35, 1.08], crane: [-10, 5, 38, 12, 1.95, 1.06], wide: [20, 8, 17, 13, 1.2, 1.02], slide: [24, -10, 9, 9, 1.18, 1.1], close: [9, 2, 8, 7, 1.1, 1],
  crash: [-20, -4, 13, 8, 1.6, 1], whip: [50, 6, 10, 9, 1.2, 1], drop: [-14, 8, 52, 11, 1.7, 1], rush: [24, -7, 3, 5, 1.8, 1]};
// the opening three shots use these: the move is over within OPEN seconds and the picture then stands still, full size, until the cut
const FAST = ['crash', 'whip', 'drop', 'rush'], OPEN = 1.1;
const part = (s, t) => FAST.includes(s.camera) && !s.move ? 1 - Math.pow(1 - clamp((t - s.t0) / Math.min(OPEN, (s.t1 - s.t0) * .7)), 3) : 1 - Math.pow(1 - clamp((t - s.t0) / (s.t1 - s.t0)), 1.8);
const LEFT = 90, RIGHT = 888, TOP = 480, BOTTOM = 1420, SOURCE = 1476;
const {islands, deg} = P;
// items built for this script by the builder agent (see city_builder.py): plain functions that get the kit and nothing else
const made = {}; for (const m of S.made ?? []) made[m.name] = {...m, build: (await import(new URL(`made_${m.name}.js`, location.href).href)).default};
const kit = Object.freeze({T, C: K.C, mat: K.mat, glow: K.glow, box: K.box, cyl: K.cyl, mesh: K.mesh, person: K.person, pack: K.pack, flag: K.flag, palm: B.palm, hip: B.hip, plate: (w, h, text) => P.sign(w, h, String(text ?? '')), water: K.water, wake: K.wake, rng: K.rng, clamp: K.clamp, lerp: K.lerp, ss: K.ss});
function madePlace(m) {
  if (!m.indoors) {                                     // the story's object stands on whatever ground the place lays there
    let own; const p = P.outdoors(() => own = m.build(kit), {seed: 31}); p.scene.updateMatrixWorld(true);
    const flows = []; own.traverse(o => o.flow && flows.push(o)); const sea = flows[0]?.level ?? -9;      // what floats on the water is no ground: people stand in a flood, never on it (2026-12-29)
    const hit = new T.Raycaster(new T.Vector3(0, 1.4, p.at[2]), new T.Vector3(0, -1, 0)).intersectObject(own, true).find(h => h.object.isMesh && !h.object.isInstancedMesh && !h.object.userData.water && !h.object.material.transparent && (sea < 0 || h.point.y < sea - .3));
    if (sea > 0) { const far = K.water(260, 200, sea - .04, undefined, false); far.position.z = 30; own.add(far); }      // a flood has no edge with a dry road behind it
    p.at[1] = sea > 0 ? Math.min(hit?.point.y ?? 0, sea - 1.15) : Math.max(p.at[1], hit?.point.y ?? 0);      // deep enough that a long skirt is in the water too
    const tick = p.tick; p.tick = t => { tick(t); own.idle?.(t); flows.forEach(o => o.flow(t)); }; p.water = flows[0]?.level; return p;
  }
  const s = P.room({wall: '#5f6f86', floor: '#4b4f5c', windows: []}), g = m.build(kit); g.position.z -= 8; s.add(g); const b = new T.Box3().setFromObject(g); return {scene: s, at: [0, 0, 6], size: 1.05, box: b, tick: t => g.idle?.(t)};
}
const places = {}, fresh = n => n == 'map' ? islands(S.map) : made[n] ? madePlace(made[n]) : P.PLACES[n](), need = (n, other) => places[n + (other ? ' other' : '')] ??= other ? P.repaint(fresh(n)) : fresh(n);
const seen = {}, shots = S.shots.map((s, i) => {
  const p = need(s.place, s.elsewhere), root = new T.Group(), things = [], folk = s.objects.some(o => ['family', 'person', 'group', 'pupils'].includes(o.kind)); root.position.set(...(folk && p.floor || p.at));      // people stand on the floor, never on the table that carries a phone
  if (s.place == 'street') root.position.x += [0, -10, 10][(seen.street = (seen.street ?? -1) + 1) % 3];      // another corner of the street each time
  root.scale.setScalar(p.size); p.scene.add(root); if (S.shots.some(x => x.objects.some(y => y.kind == 'storm'))) p.rain?.(); const m = s.move ?? MOVES[s.camera];
  const n = s.objects.length, wide = [], words = s.objects.some(o => o.text), lap = words ? -.35 : .5;   // two objects overlap a little in depth, so both stay large; never over words
  s.objects.forEach(o => { const g = made[o.kind] ? made[o.kind].build(kit, o) : PROPS[o.kind]({...o, child: S.child ?? 0, wet: S.shots.some(x => x.objects.some(y => y.kind == 'storm')), inside: made[s.place] ? !!made[s.place].indoors : ['home', 'classroom', 'jeepney_inside', 'office', 'desk', 'court', 'chamber'].includes(s.place)}), h = new T.Group(); if (o.kind == 'signpost' && s.objects.some(x => ['family', 'person', 'group', 'pupils'].includes(x.kind))) g.scale.setScalar(.78);      // beside people the sign gives way: their faces carry the feeling
    if (made[o.kind] && !g.does) { const f = []; g.traverse(x => x.figure && f.push(x)); if (f.length == 1) g.does = K.acts(f[0]); }
    h.add(g); const b = new T.Box3().setFromObject(g); g.act?.(1, 0); if (made[o.kind]) b.union(new T.Box3().setFromObject(g)); wide.push(b.max.x - b.min.x); const lift = p.water && (o.text || o.label && !folk) ? Math.max(0, (p.water - p.at[1]) / p.size + .12) : 0; h.position.y = lift; things.push({o, g, h, b, lift}); root.add(h); });
  let x = -(wide.reduce((a, b) => a + b, 0) - (n - 1) * lap) / 2; things.forEach((q, j) => { q.x = x + wide[j] / 2 - (q.b.max.x + q.b.min.x) / 2; q.h.position.x = q.x; x += wide[j] - lap; q.h.position.z = q.z = j % 2 && !words ? 1.5 : 0;
    if (q.g.flat) q.h.rotation.set(-m[3] * deg * .55, m[1] * deg * .8, 0); if (['stamp', 'tick', 'cross'].includes(q.o.action)) { q.k = mark(q.o.action, q.o.mark ?? '', q.o.colour); const z = q.b.max.z + .25, y = q.o.action == 'stamp' ? (q.b.max.y - q.b.min.y) * (q.o.kind == 'phone' ? .08 : .3) + .4 : q.b.max.y + .1; q.k.position.set(q.o.action == 'stamp' ? 0 : q.b.max.x + (q.o.text ? .75 : .1), y + (q.o.action != 'stamp' && q.o.text ? .65 : 0), z); if (q.o.kind == 'phone' && q.o.text && q.o.action != 'stamp') q.k.position.set(3.15, 6.05, z); let man = false; q.g.traverse(x => man ||= x.figure); if (man && q.o.action != 'stamp') q.k.position.set(q.b.max.x + .9, q.b.min.y + 1.5, z); q.h.add(q.k); } });      // never over a face: low, beside the feet
  if (p.water) things.forEach((q, j) => { const w = K.wake(Math.max(.8, Math.min(3.2, wide[j] * .5)), (p.water - p.at[1]) / p.size); w.position.x = q.x + (q.b.max.x + q.b.min.x) / 2; root.add(w); if (q.lift) root.add(K.box(Math.max(2.4, Math.min(6, wide[j] * .8)), q.lift + .3, 3.2, K.mat('#8d8676'), [q.x + (q.b.max.x + q.b.min.x) / 2, q.lift / 2 - .16, 0], undefined, .1)); });   // rings where the object meets the water
  root.updateMatrixWorld(true);
  let frame = p.box.clone(); if (p.view == 'map') { if (s.pins?.length) { frame = new T.Box3(); s.pins.forEach(k => frame.expandByPoint(new T.Vector3(...p.pins[k]))); frame.expandByVector(new T.Vector3(3.6, .5, 3.6)); } } else if (n) { frame = new T.Box3(); things.forEach(q => { const b = q.b.clone(); if (['tick', 'cross'].includes(q.o.action)) b.expandByPoint(new T.Vector3(q.b.max.x + 1.3, q.b.max.y + 1.3, q.b.max.z)); frame.union(b.applyMatrix4(q.h.matrixWorld)); }); }
  root.visible = false; return {...s, p, root, things, frame, m, pts: p.view == 'map' || !n ? corners(frame) : outline(things)};
});
// the real outline of the shot's objects, in every pose of what they do there: a box round them would keep the camera too far away
function outline(things) {
  const all = [], v = new T.Vector3(), take = o => o.traverseVisible(m => { const a = m.isMesh && m.geometry?.attributes.position; if (!a) return; if (m.isInstancedMesh) { corners(new T.Box3().setFromObject(m)).forEach(c => all.push(c)); return; } for (let i = 0, d = Math.max(1, Math.floor(a.count / 300)); i < a.count; i += d) all.push(v.fromBufferAttribute(a, i).applyMatrix4(m.matrixWorld).clone()); });
  for (const q of things) {
    const does = q.g.core ? null : q.g.does?.[q.o.action], away = ['walk', 'go_in', 'leave', 'turn_back'].includes(q.o.action);
    for (const f of away ? [0] : [1, .5, 0]) { does ? does(f, 0) : q.g.act?.(made[q.o.kind] && q.k ? 1 : f, 0); q.h.updateMatrixWorld(true); take(q.g.core ?? q.g); }
    if (away || !all.length) corners(q.b).forEach(c => all.push(c.applyMatrix4(q.h.matrixWorld)));
    if (['tick', 'cross'].includes(q.o.action)) all.push(new T.Vector3(q.b.max.x + 1.3, q.b.max.y + 1.3, q.b.max.z).applyMatrix4(q.h.matrixWorld));
  }
  const out = new Set(); for (let i = 0; i < 90; i++) { const y = 1 - 2 * (i + .5) / 90, r = Math.sqrt(1 - y * y), a = i * 2.39996, d = new T.Vector3(r * Math.cos(a), y, r * Math.sin(a)); let far = -1e9, at = null; for (const p of all) { const k = p.dot(d); if (k > far) far = k, at = p; } out.add(at); } return [...out];
}
function corners(b) { return [0, 1, 2, 3, 4, 5, 6, 7].map(i => new T.Vector3(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z)); }
function band(s) { return {top: TOP + (s.things.some(q => q.o.label?.includes('\n')) ? 180 : s.things.some(q => q.o.label) || s.pins?.length ? 120 : s.things.some(q => ['tick', 'cross'].includes(q.o.action)) ? 80 : 0), bottom: s.card || (S.hook && s.t0 < S.hook_until - .001) ? 1130 : BOTTOM}; }
const at0 = (s, k, r) => {                                // puts the camera where the shot has it at `k`, `r` times the fitted distance away, and says where the outline falls
  const [a0, a1, e0, e1] = s.m, map = s.p.view == 'map', az = lerp(a0, a1, k) * (map ? .35 : 1) * deg, el = (map ? lerp(66, 58, k) : lerp(e0, e1, k)) * deg, c = s.mid ??= new T.Box3().setFromPoints(s.pts).getCenter(new T.Vector3());
  cam.clearViewOffset(); cam.position.copy(c).addScaledVector(new T.Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el)), r); cam.position.y = Math.max(cam.position.y, .8); cam.lookAt(c); cam.updateMatrixWorld();
  let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9, ok = true; for (const v of s.pts) { const p = v.clone().project(cam); if (p.z >= 1) ok = false; x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x); y0 = Math.min(y0, p.y); y1 = Math.max(y1, p.y); } return {ok, x: (x0 + x1) / 2 * W / 2, y: (y0 + y1) / 2 * H / 2, w: (x1 - x0) * W / 2, h: (y1 - y0) * H / 2};
};
function aim(s, k) {
  // words keep clear of the buttons at the right edge; a figure or a thing without words may stand wider
  const [, , , , d0, d1] = s.m, wide = !s.things.length && s.p.view != 'map', free = s.things.length && !s.things.some(q => q.o.text || q.o.rows?.length || q.o.lines?.length || q.k), q = band(s), l = free ? 60 : LEFT, rt = free ? 960 : RIGHT, cx = (l + rt) / 2, cy = (q.top + q.bottom) / 2, bw = wide ? 1120 : rt - l, bh = q.bottom - q.top;
  if (s.fit == null) { let lo = 1, hi = 400; for (let i = 0; i < 24; i++) { const r = (lo + hi) / 2; ((wide ? [1] : [0, .25, .5, .75, 1]).every(u => { const e = at0(s, u, r * (wide ? 1 : lerp(d0, d1, u))); return e.ok && e.w <= bw && e.h <= bh; })) ? hi = r : lo = r; } s.fit = hi; }
  const far = lerp(d0, d1, k) * s.fit; cam.near = Math.max(.1, Math.min(4, far * .05)); const fog = s.p.scene.fog; fog.near = Math.max(90, far * 1.7); fog.far = fog.near + 170; const e = at0(s, k, far), ox = wide ? 0 : e.x, oy = wide ? 0 : e.y;
  cam.setViewOffset(W, H, W / 2 - cx + ox, H / 2 - cy - oy, W, H); cam.updateProjectionMatrix(); cam.updateMatrixWorld();
}
const rt = new T.WebGLRenderTarget(W, H, {type: T.HalfFloatType, samples: 4}), comp = new EffectComposer(R, rt), rp = new RenderPass(shots[0].p.scene, cam); comp.addPass(rp); comp.addPass(new UnrealBloomPass(new T.Vector2(W / 2, H / 2), .3, .5, .95)); comp.addPass(new OutputPass);
const fitCap = (() => { const g = document.createElement('canvas').getContext('2d'); return ls => { g.font = '800 62px M'; const w = Math.max(...ls.map(l => l.reduce((a, x) => a + g.measureText(x.w).width + 16.5, 0))); return Math.min(62, 62 * 850 / w); }; })();
for (const c of S.captions) c.size = fitCap(c.lines);
const esc = x => x.replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
window.renderAt = t0 => {
  const t = clamp(t0, 0, S.duration - 1e-4); let n = shots.findIndex(s => t < s.t1); if (n < 0) n = shots.length - 1; const s = shots[n], u = clamp((t - s.t0) / (s.t1 - s.t0)), k = part(s, t);
  shots.forEach(x => x.root.visible = x === s); const named = !s.things.length;             // a building's own sign would sit half hidden behind the object
  (s.p.signs ??= (() => { const a = []; s.p.scene.traverse(o => o.userData.sign && a.push(o)); return a.filter(o => !shots.some(x => x.p === s.p && x.root.getObjectById(o.id))); })()).forEach(o => o.visible = named); if (s.p.ring) s.p.ring.visible = !s.card; s.p.tick(t); s.p.show?.(t, s.place == 'map' ? S.map.names.map((_, i) => { const j = (s.pins ?? []).indexOf(i); return j < 0 ? 1e6 : s.pins_t[j]; }) : s.lit_t ?? 1e6, s.lit ?? 0);
  s.things.forEach(q => { const a = clamp((t - q.o.in_t) / .38), up = pop(q.o.in_t, t); q.h.visible = a > 0 || q.o.in_t <= s.t0 + .001; q.h.scale.setScalar(Math.max(.001, q.o.in_t <= s.t0 + .001 ? 1 : up)); q.h.position.y = q.lift + (1 - (q.o.in_t <= s.t0 + .001 ? 1 : ss(0, 1, a))) * 2.4;
    const long = ['calendar', 'coins', 'clock', 'bars', 'board', 'levels'].includes(q.o.kind) ? Math.min(1.6, Math.max(.6, s.t1 - q.o.act_t - .35)) : ['walk'].includes(q.o.action) ? 1.1 : ['go_in', 'look_down', 'slump', 'sleep', 'rest', 'worry', 'ask', 'relief', 'turn', 'stop_below', 'pass_line', 'leave', 'cheer', 'turn_back', 'decide'].includes(q.o.action) ? Math.min(2, Math.max(.7, (s.t1 - q.o.act_t) * .7)) : .55, f = clamp((t - q.o.act_t) / long), does = q.g.does?.[q.o.action]; does ? does(ss(0, 1, f), t) : q.g.act?.(made[q.o.kind] && q.k ? 1 : f, t); q.g.idle?.(t); q.k?.at(clamp((t - q.o.act_t) / .18)); });
  passers(s, t); lamps(s); aim(s, k); rp.scene = s.p.scene; comp.render();
  // the words: two lines with fixed places, so nothing moves when a line wraps or a word is highlighted
  let c = null; for (const x of S.captions) if (t >= x.on - .11) c = x; $('#cap').innerHTML = c ? c.lines.map((l, i) => `<div style="top:${i * 88}px;font-size:${c.size}px">` + l.map(w => `<span class="${w.key ? 'key' : ''}" style="${t < w.t - .05 ? 'visibility:hidden' : ''}">${esc(w.w)}</span>`).join('') + '</div>').join('') : '';
  $('#src').textContent = s.source ? 'Source: ' + s.source : ''; const b = band(s); let L = '', D = ''; const high = s.things.length < 2 ? 1e6 : Math.min(...s.things.map(q => (1 - new T.Vector3((q.b.max.x + q.b.min.x) / 2, q.b.max.y, 0).applyMatrix4(q.h.matrixWorld).project(cam).y) * H / 2)); const put = (text, v, on, w) => { if (t < on) return; const p = v.clone().project(cam), X = (p.x + 1) * W / 2, Y = (1 - p.y) * H / 2, q = clamp((t - on) / .25), half = Math.min(400, Math.max(...text.split('\n').map(line => line.length)) * 13.5 + 28), from = w?.clone().project(cam), x = clamp(from ? (from.x + 1) * W / 2 : X, 62 + half, 916 - half), y = Math.max(b.top - 32, Math.min(from ? (1 - from.y) * H / 2 : Math.min(Y, high) - 60, b.bottom - 100)); D += `<div class="lab" style="left:${x}px;top:${y}px;opacity:${q}">${esc(text)}</div>`; L += `<line x1="${x}" y1="${y}" x2="${lerp(x, X, q)}" y2="${lerp(y, Y, q)}" stroke="#ffab3d" stroke-width="4"/><circle cx="${X}" cy="${Y}" r="${9 * q}" fill="#ffab3d"/>`; };
  s.things.forEach(q => q.o.label && put(q.o.label, new T.Vector3(q.g.tip?.[0] ?? 0, q.g.tip?.[1] ?? q.b.max.y, (q.b.max.z + q.b.min.z) / 2).applyMatrix4(q.h.matrixWorld), q.o.in_t + .15, q.g.tag && new T.Vector3(...q.g.tag, 0).applyMatrix4(q.h.matrixWorld))); (s.pins ?? []).forEach((j, i) => put(S.map.names[j], new T.Vector3(...s.p.pins[j]), s.pins_t[i] + .1)); $('#labs').innerHTML = D; $('#lines').innerHTML = L;
  const big = $('#big'); if (s.card && t >= s.card.t) { big.innerHTML = `<b>${esc(s.card.big)}</b><small>${esc(s.card.small ?? '')}</small>`; big.style.opacity = clamp((t - s.card.t) / .2); const w = big.firstChild; w.style.fontSize = Math.min(210, 1180 / Math.max(4, s.card.big.length) ) + 'px'; const l = big.lastChild; l.style.fontSize = Math.min(46, 1330 / Math.max(1, (s.card.small ?? '').length)) + 'px'; } else big.innerHTML = '';
  const hk = $('#hook'); hk.style.opacity = S.hook && t < S.hook_until ? 1 : 0; if (S.hook && !hk.textContent) { hk.textContent = S.hook; let z = 92; do { hk.style.fontSize = z + 'px'; z -= 4; } while (hk.scrollHeight > 300 && z > 44); }
  if (S.hook && s.card && t < S.hook_until) big.innerHTML = '';
  now = s; at = t;
};
// a passer-by who would show behind, inside or beside the shot's object is left out of that whole shot
function passers(s, t) {
  const all = s.p.walkers ??= (() => { const a = []; s.p.scene.traverse(o => o.userData.walker && a.push(o)); return a; })(); if (!all.length) return;
  if (!s.out) { s.out = new Set(); if (s.things.length) for (const u of [0, .25, .5, .75, 1]) { s.p.tick(lerp(s.t0, s.t1, u)); aim(s, part(s, lerp(s.t0, s.t1, u))); s.p.scene.updateMatrixWorld(true); const xs = corners(s.frame).map(v => v.project(cam).x), a = Math.min(...xs) - .1, b = Math.max(...xs) + .1; all.forEach((w, i) => { const x = w.getWorldPosition(new T.Vector3()).project(cam).x; if (x > a && x < b) s.out.add(i); }); } s.p.tick(t); }
  all.forEach((w, i) => w.visible = !s.out.has(i));
}
// a street lamp between the camera and the shot's object would shine over it
function lamps(s) {
  const all = s.p.lamps ??= (() => { const a = []; s.p.scene.traverse(o => o.userData.lamp && a.push(o)); return a; })(); if (!all.length) return;
  if (!s.dark) { aim(s, 1); s.p.scene.updateMatrixWorld(true); const near = cam.position.distanceTo(s.mid); s.dark = s.things.length ? all.map(o => { o.geometry.computeBoundingSphere(); return o.localToWorld(o.geometry.boundingSphere.center.clone()).distanceTo(cam.position) < near + 1; }) : all.map(() => false); }
  all.forEach((o, i) => o.visible = !s.dark[i]);
}
let now = null, at = 0;
// what the page can say about its own frame: words outside their bands, labels on each other, an object cut off
window.layoutCheck = () => {
  const out = [], r = e => e.getBoundingClientRect(), labs = [...document.querySelectorAll('.lab')], src = $('#src'); for (const e of document.querySelectorAll('#cap span,.lab,#big b,#big small')) { if (!e.textContent || getComputedStyle(e).visibility == 'hidden') continue; const q = r(e); if (q.left < 50 || q.right > 922 || q.top < 200 || q.bottom > SOURCE) out.push(`outside: ${e.textContent.slice(0, 24)} ${[q.left, q.right, q.top, q.bottom].map(Math.round)}`); }
  const hk = $('#hook'); if (hk.style.opacity === '1' && (hk.scrollHeight > 306 || hk.scrollWidth > 874)) out.push('the hook does not fit');
  if (src.textContent && (r(src).right > 922 || r(src).bottom > 1560)) out.push('source line too long'); labs.forEach((a, i) => { const p = r(a); if (p.top < 420) out.push('label on the caption: ' + a.textContent); for (const b of labs.slice(i + 1)) { const q = r(b); if (p.left < q.right && q.left < p.right && p.top < q.bottom && q.top < p.bottom) out.push(`labels meet: ${a.textContent} / ${b.textContent}`); } });
  // a card or a plot seen from its edge is a line: nobody knows it
  if (now && S.captions.length && at > now.t0 + .8 * (now.t1 - now.t0) && cam.getWorldDirection(new T.Vector3()).y > -.42) now.things.forEach(q => { const z = q.b.getSize(new T.Vector3()); if (z.y < .25 * Math.min(z.x, z.z)) out.push(`${q.o.kind} lies flat and is seen from its edge: use the camera \`top\``); });
  // words on an item built for this script must be big enough to read on a phone by the end of its shot
  if (now && at > now.t0 + .8 * (now.t1 - now.t0)) now.things.forEach(q => q.g.traverse(o => { if (!o.userData.letters) return; const a = o.getWorldPosition(new T.Vector3()), up = new T.Vector3(0, o.userData.letters, 0).applyQuaternion(o.getWorldQuaternion(new T.Quaternion())).multiplyScalar(o.getWorldScale(new T.Vector3()).y).add(a), px = Math.abs(up.project(cam).y - a.project(cam).y) * H / 2; if (Math.round(px) < 34) out.push(`the words on ${q.o.kind} are ${Math.round(px)} pixels tall and need 34: a larger plate, fewer letters or fewer objects`); }));
  if (now) for (const v of now.pts.map(v => v.clone())) { const p = v.project(cam), x = (p.x + 1) * W / 2, y = (1 - p.y) * H / 2; if (now.camera != 'wide' && now.objects.length && (x < 20 || x > 1030 || y < 420 || y > (now.card ? 1200 : 1480))) { out.push(`object leaves its band ${Math.round(x)},${Math.round(y)}`); break; } } return out;
};
window.DUR = S.duration; window.ready = true;
