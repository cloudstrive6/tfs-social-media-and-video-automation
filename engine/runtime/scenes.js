/* Scene templates: a small set of fixed layouts, filled from window.SPEC and timed to the voice.
   Every time in the spec is in seconds from the start of the film. Nothing here decides what a scene says:
   the plan gives the words, and this file only lays them out and moves them. */
import * as THREE from "three";
window.__hfTimelinesBuilding = true;
const SPEC = window.SPEC, TOTAL = SPEC.duration;
const stage = document.getElementById("stage");
const WIPE = { town: "#D9232F", cork: "#D9232F", paper: "#1F5F5B", teal: "#F2C230" };
const BG = { hook: "town", end: "town", doc_list: "cork", quote: "cork", cards: "paper", question: "teal", map: "teal", graph: "paper", sources: "teal" };
const px = (v) => (typeof v === "number" ? v + "px" : v);
const UNITLESS = new Set(["lineHeight", "opacity", "zIndex", "fontWeight"]);
/* The two frames a plan may ask for: "vertical" (1080 x 1920, the Short, and every plan that names no format) and
   "wide" (1920 x 1080, a landscape video). The templates are the same in both. This table holds every place and size
   that differs, so the wide frame is laid out for its own shape, never the vertical one scaled or set in a band.

   The safe width of a vertical video. The platform's buttons stand over the right-hand 15 percent of the frame, so
   nothing with words on it may pass x = 918, and none comes nearer the left edge than 60. A box that swells on a
   beat (GROW at most) inside a scene that has drifted (1.03 at most, about x = 540) is X0 + WIDE: 90 to 890 at
   rest, 60 to 917 at its largest. A thing that never swells may take EDGE + REACH: 74 to 906, 60 to 917 drifted.

   The safe area of a wide video is x 96 to 1824 and y 54 to 1026 (no buttons stand over a landscape player). The
   same sums about x = 960 give X0 + WIDE 160 to 1760 (104 to 1817 at its largest) and EDGE + REACH 124 to 1796
   (99 to 1821 drifted). Its captions sit in a band at y 920 to 1010, so every box ends above y 856 at rest: drifted
   (1.03 about y = 475, and 18 px) and swollen, it still ends above 920. Nothing starts above y 186 either, so the
   logo in the top left corner (y 54 to 146) never stands over words.
   tests/test_scenes.py works these sums out again from the numbers here, and measures the real page */
const FORMATS = {
  vertical: { X0: 90, WIDE: 800, EDGE: 74, REACH: 832, PLATE: 832, frame: [1080, 1920],
    town: { span: 44, lift: 22, endLift: 0 },
    hook: { chip: [90, 300, 800, 330], card: [160, 700], away: { y: -110, scale: 0.74 } },
    docs: { row: false, high: 270, gap: 46, mid: 850, lines: 3 },
    quote: { top: 300, least: 430, foot: 1392, padX: 54, padY: 64 },
    cards: { pair: { w: 800, h: 530, at: [[90, 300], [90, 850]] }, one: { w: 800, h: 900, at: [[90, 390]] },
      alone: { y: 275 }, home: { y: 0 } },
    question: { lead: 300, bub: [90, 480, 800, 800] },
    map: { chip: 376, side: false, top: 410, tallest: 940, head: 286, headW: 832, floor: 420, foot: 1424 },
    graph: { side: false, title: 286, unit: 394, card: 460, foot: 1424, headW: 832, Y0: 170, Y1: 650, tick: 676, art: 810 },
    sources: { row: false, mid: 848, gap: 22, lines: 3 },
    end: { bub: [90, 262, 800, 420], bar: [90, 1130, 800, 200], barMax: 150 } },
  wide: { X0: 160, WIDE: 1600, EDGE: 124, REACH: 1672, PLATE: 1400, frame: [1920, 1080],
    town: { span: 104, lift: 4, endLift: -16 },
    hook: { chip: [260, 200, 1400, 330], card: [1110, 170], away: { x: -360, scale: 0.66 } },
    docs: { row: true, high: 520, gap: 60, mid: 522, lines: 6, each: [0, 0, 640, 480] },
    quote: { top: 196, least: 330, foot: 846, padX: 70, padY: 48 },
    cards: { pair: { w: 780, h: 640, at: [[160, 200], [980, 200]] }, one: { w: 1400, h: 646, at: [[260, 200]] },
      alone: { x: 410 }, home: { x: 0 } },
    question: { lead: 196, bub: [260, 330, 1400, 500] },
    map: { chip: 784, side: true, top: 312, tallest: 544, head: 196, headW: 832, floor: 190, foot: 856 },
    graph: { side: true, title: 196, unit: 296, card: 352, foot: 856, headW: 832, labelW: 800, Y0: 110, Y1: 370, tick: 394, art: 500 },
    sources: { row: true, mid: 518, gap: 30, lines: 5, high: 480 },
    end: { bub: [360, 190, 1200, 320], bar: [460, 712, 1000, 150], barMax: 116 } },
};
const F = FORMATS[SPEC.format || "vertical"];
const { X0, WIDE, EDGE, REACH, PLATE } = F, GROW = 1.04, MID = X0 + WIDE / 2;

function box(parent, cls, css = {}, text) {
  const d = document.createElement("div");
  if (cls) d.className = cls;
  for (const [k, v] of Object.entries(css)) d.style[k] = UNITLESS.has(k) ? v : px(v);
  if (text !== undefined) d.textContent = text;
  parent.appendChild(d);
  return d;
}

function draw(parent, tag, attrs = {}) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  parent.appendChild(node);
  return node;
}

/* text with one part marked: the mark is an exact part of the text, checked before the page is built */
function marked(node, text, mark) {
  const at = mark ? text.indexOf(mark) : -1;
  if (at < 0) { node.textContent = text; return null; }
  node.textContent = "";
  node.appendChild(document.createTextNode(text.slice(0, at)));
  const span = document.createElement("span");
  span.className = "mark"; span.textContent = mark; node.appendChild(span);
  node.appendChild(document.createTextNode(text.slice(at + mark.length)));
  return span;
}

/* every text is shrunk until it fits its box. One that still does not fit at its smallest size stops the render */
const misfits = [];
function fit(node, max, min) {
  let size = max;
  node.style.fontSize = size + "px";
  const over = () => node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1;
  while (over() && size > min) { size -= 2; node.style.fontSize = size + "px"; }
  if (over()) misfits.push(node.textContent.slice(0, 60));
  return size;
}
/* the words of a text as spans, so that they can arrive a few at a time. A marked part keeps its one span */
function worded(node) {
  const out = [];
  const split = (parent) => [...parent.childNodes].forEach((child) => {
    if (child.nodeType !== 3) return split(child);
    const bits = document.createDocumentFragment();
    child.textContent.split(/(\s+)/).forEach((bit) => {
      if (!bit.trim()) return bits.appendChild(document.createTextNode(bit));
      const word = document.createElement("span");
      word.textContent = bit; bits.appendChild(word); out.push(word);
    });
    parent.replaceChild(bits, child);
  });
  split(node);
  return out;
}
/* a source's name is never drawn smaller than 38 px (capitals 22 px high): it wraps onto more lines instead */
const CREDIT = 38;
function credit(node, width, lines = 3) {
  Object.assign(node.style, { whiteSpace: "normal", width: width + "px", height: Math.ceil(lines * 40 * 1.25) + 2 + "px" });
  let size = fit(node, 40, CREDIT);
  node.style.height = "auto";
  const high = node.offsetHeight;
  node.style.fontSize = CREDIT + "px";                     // the smaller size only when it saves a line
  if (node.offsetHeight < high) size = CREDIT; else node.style.fontSize = size + "px";
  return size;
}
function inLine(parent, text) {
  const span = document.createElement("span");
  span.textContent = text; span.style.whiteSpace = "nowrap"; parent.appendChild(span);
  return span;
}
function fitLine(node, max, min, width) {
  let size = max;
  node.style.fontSize = size + "px";
  while (node.offsetWidth > width && size > min) { size -= 1; node.style.fontSize = size + "px"; }
  if (node.offsetWidth > width) misfits.push(node.textContent.slice(0, 60));
  return size;
}

/* ---------- the town: a made-up town in the teal of the card scenes, one yellow route, one red pin. Seeded, so every render is the same ---------- */
function town(canvas) {
  let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  const [tw, th] = F.frame;
  renderer.setSize(tw, th, false); renderer.setClearColor(0x1F5F5B);
  const scene = new THREE.Scene(); scene.fog = new THREE.Fog(0x1F5F5B, 70, 150);
  const cam = new THREE.PerspectiveCamera(38, tw / th, 0.1, 400);
  scene.add(new THREE.AmbientLight(0xffffff, 1.25));
  const sun = new THREE.DirectionalLight(0xfff1d6, 1.9); sun.position.set(-30, 60, 20); scene.add(sun);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), new THREE.MeshLambertMaterial({ color: 0x174845 }));
  ground.rotation.x = -Math.PI / 2; scene.add(ground);
  const WP = [[-8, 20], [-8, 4], [4, 4], [4, -16], [16, -16], [16, -36]];
  const onRoute = (x, z) => WP.some((p, i) => i && Math.abs(x - (p[0] + WP[i - 1][0]) / 2) < Math.abs(p[0] - WP[i - 1][0]) / 2 + 3
    && Math.abs(z - (p[1] + WP[i - 1][1]) / 2) < Math.abs(p[1] - WP[i - 1][1]) / 2 + 3);
  const mat = (c) => new THREE.MeshLambertMaterial({ color: c });
  const white = mat(0x3F8A84), cream = mat(0x2F736E), green = mat(0x123B39);
  /* a wide frame sees far more of the town to each side, so it is built wider. The blocks of the narrow town come
     first and in the same order, so the vertical town is the same one it always was */
  const blocks = [];
  for (let gx = -44; gx <= 44; gx += 12) for (let gz = -84; gz <= 36; gz += 12) blocks.push([gx, gz]);
  for (let gx = -F.town.span; gx <= F.town.span; gx += 12) for (let gz = -84; gz <= 36; gz += 12) if (Math.abs(gx) > 44) blocks.push([gx, gz]);
  for (const [gx, gz] of blocks) {
    const park = rnd() < 0.12;
    for (let i = 0; i < 2; i++) for (let j = 0; j < 2; j++) {
      const x = gx + 2 + i * 5, z = gz + 2 + j * 5; const r = rnd(), r2 = rnd();
      if (onRoute(x, z)) continue;
      if (park) { const m = new THREE.Mesh(new THREE.BoxGeometry(4.4, 0.3, 4.4), green); m.position.set(x, 0.15, z); scene.add(m); continue; }
      const h = 2 + r * r * 13; const m = new THREE.Mesh(new THREE.BoxGeometry(4.2, h, 4.2), r2 < 0.5 ? white : cream);
      m.position.set(x, h / 2, z); scene.add(m);
    }
  }
  const pts = [];
  WP.forEach((p, i) => {
    if (!i) return pts.push(new THREE.Vector3(p[0], 0.25, p[1]));
    const a = WP[i - 1];
    for (let k = 1; k <= 24; k++) pts.push(new THREE.Vector3(a[0] + (p[0] - a[0]) * k / 24, 0.25, a[1] + (p[1] - a[1]) * k / 24));
  });
  const curve = new THREE.CatmullRomCurve3(pts, false, "catmullrom", 0.05);
  const tube = new THREE.Mesh(new THREE.TubeGeometry(curve, 400, 0.75, 8, false), new THREE.MeshBasicMaterial({ color: 0xF2C230, fog: false }));
  tube.scale.y = 0.35; scene.add(tube);
  const dot = new THREE.Mesh(new THREE.SphereGeometry(1.25, 20, 14), new THREE.MeshBasicMaterial({ color: 0xF2C230, fog: false })); scene.add(dot);
  const pin = new THREE.Group(); const red = new THREE.MeshLambertMaterial({ color: 0xD9232F, fog: false });
  const head = new THREE.Mesh(new THREE.SphereGeometry(2.1, 24, 16), red); head.position.y = 6.2; pin.add(head);
  const cone = new THREE.Mesh(new THREE.ConeGeometry(1.5, 4.6, 20), red); cone.rotation.x = Math.PI; cone.position.y = 2.5; pin.add(cone);
  pin.position.set(16, 0, -36); scene.add(pin);
  const state = { p: 0.02, pin: 0, pull: 0.55, lift: 0 };  // route drawn 0..1, pin drop 0..1, camera pull-back 0..1,
                                                           // and how far the view is lifted, to seat the route higher
  const draw = () => {
    const p = Math.min(1, Math.max(0.001, state.p));
    tube.geometry.setDrawRange(0, Math.floor(400 * p) * 8 * 6);
    const at = curve.getPointAt(p); dot.position.copy(at); dot.position.y = 0.9;
    pin.visible = state.pin > 0; pin.position.y = (1 - state.pin) * 26; pin.scale.setScalar(0.6 + 0.4 * state.pin);
    const look = at.clone().lerp(new THREE.Vector3(8, 0, -22), state.pull);
    cam.position.set(look.x - 9 + 6 * state.pull, 60 + 50 * state.pull, look.z + 27 + 22 * state.pull);
    cam.lookAt(look.x, 0, look.z - 6 + state.lift);
    renderer.render(scene, cam);
  };
  return { state, draw };
}

/* ---------- the page. It marks <html> with data-scenes="ok" once built, or data-scenes-error with the reason ---------- */
try {
const scenes = SPEC.scenes.map((s, i) => {
  const bg = BG[s.kind];
  const root = box(stage, "sc bg-" + bg);
  root.id = "sc" + i;
  const drift = box(root, "dr");
  return { ...s, i, bg, root, drift, inner: box(drift, "in") };
});
const usesTown = scenes.some((s) => s.bg === "town");
let city = null;
if (usesTown) {
  const canvas = document.createElement("canvas");
  canvas.id = "gl"; canvas.width = F.frame[0]; canvas.height = F.frame[1]; canvas.style.visibility = "hidden";
  stage.insertBefore(canvas, stage.firstChild);
  city = town(canvas);
}
const wipeEl = box(stage, ""); wipeEl.id = "wipe";
const fol = box(stage, "", {}, "FOLLOW " + (SPEC.handle || "")); fol.id = "fol";
const logo = document.createElement("img"); logo.id = "logo"; logo.src = "logo.png"; stage.appendChild(logo);
const caps = box(stage, ""); caps.id = "caps";
const capEls = SPEC.captions.map(() => box(caps, "cap"));
const capText = SPEC.captions.map((c, n) => inLine(capEls[n], c.text));

const tl = gsap.timeline({ paused: true });
const hidden = (nodes) => tl.set(nodes, { autoAlpha: 0 }, 0);
const land = (node, t, from = {}) => tl.fromTo(node, { autoAlpha: 0, y: -70, rotation: -5, scale: 1.12, ...from },
  { autoAlpha: 1, y: 0, rotation: 0, scale: 1, duration: 0.34, ease: "back.out(1.6)" }, t);
/* a box as wide as the safe width lands with less swing, so that it is inside that width by the time it is half shown */
const landWide = (node, t, from = {}) => land(node, t, { scale: 1.03, rotation: -3, ...from });
const rise = (node, t, from = { y: 26 }) => tl.fromTo(node, { autoAlpha: 0, ...from },
  { autoAlpha: 1, x: 0, y: 0, duration: 0.24, ease: "power3.out" }, t);
const pop = (node, t, from = 0.5) => tl.fromTo(node, { autoAlpha: 0, scale: from },
  { autoAlpha: 1, scale: 1, duration: 0.3, ease: "back.out(1.7)" }, t);
const or = (value, fallback) => (typeof value === "number" ? value : fallback);
/* a beat: a small, quick swell of something already on screen, for a scene that has nothing more to land. The plan
   gives the times (beats_t). `pick` returns what swells at a time, or nothing when the frame is still empty */
const swell = (node, t, to = GROW) => tl.fromTo(node, { scale: 1 },
  { scale: to, duration: 0.17, ease: "power2.out", yoyo: true, repeat: 1, immediateRender: false }, t);
const beats = (s, pick) => (s.beats_t || []).filter((t) => typeof t === "number")
  .forEach((t, k) => [].concat(pick(t, k) || []).forEach((node) => swell(node, t, node.dataset.swell ? +node.dataset.swell : GROW)));

const build = {
  /* the opening: big words on the first frame, over the town. A sample card can land under them */
  hook(s) {
    const K = F.hook, [cx, cy, cw, ch] = K.chip;
    const chip = box(s.inner, "chip", { left: cx, top: cy, width: cw, height: ch });
    const big = box(chip, "abs anton", { left: 0, top: 34, whiteSpace: "nowrap", lineHeight: "220px" }, s.big);
    fitLine(big, 210, 72, cw - 60); big.style.left = (cw - 10 - big.offsetWidth) / 2 + "px";
    if (s.small) fitLine(inLine(box(chip, "abs cour", { left: 0, width: cw - 10, top: 256, textAlign: "center", color: "#5E4A33" }), s.small), 38, 32, cw - 36);
    tl.fromTo(chip, { autoAlpha: 1, scale: 1.06 }, { autoAlpha: 1, scale: 1, duration: 0.3, ease: "back.out(2)" }, s.t0);
    const turn = or(s.prop_t, s.t0 + (s.t1 - s.t0) * 0.5);
    if (s.prop) {
      /* the sample card lands under the words in a vertical frame, and beside them in a wide one */
      const card = box(s.inner, "chip", { left: K.card[0], top: K.card[1], width: 660, height: 390 });
      box(card, "abs", { left: 44, top: 120, width: 170, height: 200, background: "#D8CBAA", borderRadius: 10 });
      fitLine(box(card, "abs anton", { left: 44, top: 34, whiteSpace: "nowrap" }, s.prop.title), 64, 40, 560);
      box(card, "abs", { left: 250, top: 140, width: 340, height: 22, background: "#D8CBAA" });
      box(card, "abs", { left: 250, top: 190, width: 270, height: 22, background: "#D8CBAA" });
      box(card, "abs cour", { left: 250, top: 250, fontSize: 54, color: "#D9232F", letterSpacing: ".12em" }, "SAMPLE");
      hidden(card);
      tl.to(chip, { ...K.away, duration: 0.3, ease: "power2.inOut" }, turn - 0.12);
      land(card, turn, { y: 240, rotation: 6 });
    }
    /* the view is lifted, so the route runs through the middle of the frame and ends above the caption band */
    tl.fromTo(city.state, { p: 0.02, pin: 0, pull: 0.55, lift: F.town.lift }, { p: 0.7, duration: s.t1 - s.t0, ease: "power1.inOut" }, s.t0);
    tl.to(city.state, { pull: 0.15, duration: turn - s.t0, ease: "power2.out" }, s.t0);
    tl.to(city.state, { pull: 0.5, duration: s.t1 - turn, ease: "power1.inOut" }, turn);
  },

  /* two or three documents, each pinned with its full label. With shells_t the sheets are pinned first, with two
     faint lines where the name will go, and each name is typed on its sheet when its own time comes */
  doc_list(s) {
    /* a vertical frame stacks the sheets; a wide one stands them side by side, each a narrower, taller sheet */
    const D = F.docs, t = or(s.docs_t, s.t0 + 0.4), n = s.docs.length, high = D.high, gap = D.gap;
    const cw = D.row ? D.each[n] : WIDE, left = D.row ? MID - (n * cw + (n - 1) * gap) / 2 : X0;
    const top = D.row ? D.mid - high / 2 : D.mid - (n * high + (n - 1) * gap) / 2;
    const made = s.docs.map((label, k) => {
      const card = box(s.inner, "card", D.row ? { left: left + k * (cw + gap), top, width: cw, height: high }
        : { left, top: top + k * (high + gap), width: cw, height: high });
      box(card, "pin", { left: cw / 2 - 17, top: -14 });
      const text = box(card, "abs cour", { left: 40, top: 0, textAlign: "center", color: "#1E1A16" }, label);
      credit(text, cw - 80, D.lines); text.style.top = (high - text.offsetHeight) / 2 + 6 + "px";
      const named = or((s.each_t || [])[k], t + k * 0.22), shell = (s.shells_t || [])[k];
      const at = typeof shell === "number" ? Math.min(shell, named) : named;
      hidden(card); landWide(card, at, k % 2 ? { rotation: 3 } : {});
      if (at < named) {
        const b1 = Math.min(560, cw - 120), b2 = Math.min(380, cw - 200);
        const blank = [box(card, "abs", { left: cw / 2 - b1 / 2, top: high / 2 - 33, width: b1, height: 22, background: "#D8CBAA" }),
          box(card, "abs", { left: cw / 2 - b2 / 2, top: high / 2 + 17, width: b2, height: 22, background: "#D8CBAA" })];
        hidden(text);
        tl.to(blank, { autoAlpha: 0, duration: 0.12 }, named - 0.06);
        rise(text, named, { y: 14 });
        tl.fromTo(card, { scale: 1 }, { scale: 1.035, duration: 0.15, ease: "power2.out", yoyo: true, repeat: 1, immediateRender: false }, named);
      }
      return { card, at };
    });
    /* the pinned documents swell in turn */
    beats(s, (at, k) => { const up = made.filter((m) => m.at + 0.4 <= at); return up.length ? up[k % up.length].card : null; });
  },

  /* a source's own words on a sheet, with part of them marked as they are said */
  quote(s) {
    const Q = F.quote, label = box(s.inner, "label", { left: EDGE, top: Q.top }, s.label);
    let under = Q.top + label.offsetHeight;
    const to = s.to ? box(s.inner, "label", { left: EDGE, top: under + 12 }, s.to) : null;
    if (to) under += 12 + to.offsetHeight;
    /* the sheet starts under the labels, however many lines they took, and ends just above the captions */
    const top = Math.max(Q.least, under + 26), tall = Q.foot - top;
    const sheet = box(s.inner, "abs", { left: X0, top, width: WIDE, height: tall, background: "#FFFDF6", boxShadow: "0 18px 34px rgba(30,18,8,.42)", transformOrigin: "50% 0" });
    const fold = box(sheet, "abs", { left: 0, top: tall / 2 - 2, width: WIDE, height: 4, background: "#E4DAC2" });
    const words = box(sheet, "abs cour", { left: Q.padX, top: Q.padY, width: WIDE - 2 * Q.padX, height: tall - 2 * Q.padY, lineHeight: 1.3, color: "#1E1A16" });
    const mark = marked(words, "“" + s.quote + "”", s.mark);
    fit(words, 76, 38);
    /* the times a plan leaves out are filled in, and none may come before the one it depends on */
    const tLabel = or(s.label_t, s.t0 + 0.1), tSheet = Math.max(tLabel, or(s.sheet_t, tLabel + 0.7));
    const tOpen = Math.max(tSheet + 0.3, or(s.open_t, tSheet + 0.6)), tMark = Math.max(tOpen + 0.3, or(s.mark_t, tOpen + 0.5));
    const tEnd = Math.max(tMark + 0.6, or(s.mark_end_t, s.t1 - 0.6));
    hidden([label, sheet, words].concat(to ? [to] : []));
    rise(label, tLabel, { y: 40 });
    if (to) rise(to, tLabel + 0.3, { y: 30 });
    tl.fromTo(sheet, { autoAlpha: 0, y: -90, scaleY: 0.5 }, { autoAlpha: 1, y: 0, scaleY: 0.5, duration: 0.3, ease: "back.out(1.4)" }, tSheet);
    tl.to(sheet, { scaleY: 1, duration: 0.3, ease: "power3.out" }, tOpen);
    tl.to(fold, { autoAlpha: 0, duration: 0.2 }, tOpen + 0.1);
    tl.to(words, { autoAlpha: 1, duration: 0.16 }, tOpen + 0.3);
    /* with build_t the words are written in a few at a time, the first of them as soon as the sheet is open */
    const steps = (s.build_t || []).filter((t) => typeof t === "number");
    const bits = steps.length ? worded(words) : [];
    hidden(bits);
    bits.forEach((bit, i) => tl.to(bit, { autoAlpha: 1, duration: 0.14 },
      i ? Math.max(tOpen + 0.3, steps[Math.floor(i * steps.length / bits.length)]) : tOpen + 0.3));
    if (mark) tl.to(mark, { "--w": "100%", duration: tEnd - tMark, ease: "none" }, tMark);
    tl.to(sheet, { scale: 1.035, duration: 0.16, ease: "power2.out", yoyo: true, repeat: 1 }, tEnd + 0.05);
    beats(s, (at) => (at >= tOpen + 0.4 && Math.abs(at - tEnd - 0.05) > 0.5 ? sheet : null));
  },

  /* one or two source cards. In a vertical frame each is as wide as the safe width, the first stands alone in the
     middle, then moves up when the second lands under it. In a wide frame the two stand side by side, so the first
     moves to the left when the second lands beside it. A card's words arrive with it: the label at once, the rule a
     few words at a time. Where words are still to come, faint bars stand in their lines until they are written */
  cards(s) {
    const C = F.cards, two = s.cards.length > 1, P = two ? C.pair : C.one, W = P.w, H = P.h;
    const made = s.cards.map((c, n) => {
      const card = box(s.inner, "src", { left: P.at[n][0], top: P.at[n][1], width: W, height: H, transformOrigin: "50% 50%" });
      const lab = box(card, "abs lab", { left: 30, top: 22 }, c.label);
      credit(lab, W - 70);
      const under = 22 + lab.offsetHeight + 14;
      const line = box(card, "abs", { left: 30, top: under, width: W - 70, height: 4, background: "#1E1A16", transformOrigin: "0 50%" });
      const pair = c.rules.length > 1, room = H - 34 - (under + 22), high = pair ? (room - 14) / 2 : room;
      const rules = c.rules.map((text, k) => {
        const rule = box(card, "abs rule", { left: 30, top: under + 22 + k * (high + 14), width: W - 70, height: high });
        const mark = marked(rule, text, k === 0 ? c.mark : null);
        fit(rule, pair ? 60 : two ? 84 : 120, 40);
        return { rule, mark };
      });
      return { card, rules, c, line };
    });
    const [a, b] = made;
    hidden(made.map((m) => m.card));
    tl.set(a.card, { autoAlpha: 1, ...(two ? C.alone : C.home), scale: GROW }, s.t0 + 0.01);
    if (b) {
      const t = b.c.in_t;
      tl.to(a.card, { ...C.home, scale: 1, duration: 0.26, ease: "power3.inOut" }, t - 0.4);
      landWide(b.card, t, { y: -50, rotation: 2 });
    }
    /* a faint bar under every run of words that is still to be written: the words of one line that arrive at the
       same time. Each bar goes just before its words do, so a still frame reads as a card that is being filled.
       `when` gives the time of a word. Words that are there almost as soon as the card is get no bar */
    const waits = (card, rule, words, shown, when) => {
      const runs = [], thick = Math.max(18, Math.round(parseFloat(rule.style.fontSize) * 0.45));
      words.forEach((word, i) => {
        const t = when(i), run = runs[runs.length - 1], right = word.offsetLeft + word.offsetWidth;
        if (run && run.t === t && Math.abs(run.top - word.offsetTop) < 4) run.right = Math.max(run.right, right);
        else runs.push({ t, top: word.offsetTop, left: word.offsetLeft, right, high: word.offsetHeight });
      });
      runs.filter((run) => run.t >= shown + 0.4).forEach((run) => {
        const bar = box(card, "abs", { left: rule.offsetLeft + run.left, top: rule.offsetTop + run.top + (run.high - thick) / 2,
          width: run.right - run.left, height: thick, background: "#D8CBAA" });
        tl.to(bar, { autoAlpha: 0, duration: 0.12 }, run.t - 0.06);
      });
    };
    made.forEach(({ card, rules, c }, n) => {
      const shown = n ? c.in_t : s.t0;
      const times = rules.map((_, k) => or((c.rules_t || [])[k], shown));
      times[0] = Math.min(times[0], shown + 0.25);          // real words within a quarter second: never a blank card
      const steps = (c.build_t || []).filter((t) => typeof t === "number");
      const words = steps.length ? worded(rules[0].rule) : [];
      let last = times[0];
      if (words.length) {
        hidden(words);
        const at = words.map((word, i) => {
          const t = steps[Math.floor(i * steps.length / words.length)];
          last = i ? Math.max(shown + 0.05, t) : Math.max(shown + 0.05, Math.min(t, shown + 0.25));
          tl.to(word, { autoAlpha: 1, duration: 0.14 }, last);
          return last;
        });
        waits(card, rules[0].rule, words, shown, (i) => at[i]);
      } else if (times[0] > shown + 0.05) { hidden(rules[0].rule); rise(rules[0].rule, times[0]); }
      rules.forEach(({ rule, mark }, k) => {
        if (k && times[k] > shown + 0.05) {
          waits(card, rule, worded(rule), shown, () => times[k]);
          hidden(rule); rise(rule, times[k]);
        }
        if (!mark) return;
        const t = Math.max(or(c.mark_t, times[k] + 0.4), last + 0.15);
        tl.to(mark, { "--w": "100%", duration: Math.max(0.4, or(c.mark_end_t, t + 0.5) - t), ease: "power1.inOut" }, t);
      });
    });
    /* a beat on a card: the ink line under its source is drawn again, and its first rule swells */
    beats(s, (at) => {
      const m = b && at >= b.c.in_t + 0.5 ? b : a;
      tl.fromTo(m.line, { scaleX: 0 }, { scaleX: 1, duration: 0.45, ease: "power2.out", immediateRender: false }, at);
      return m.rules[0].rule;
    });
  },

  /* the question to ask, word by word on a card with a speech tail: the same sheet, ink line and type as the cards */
  question(s) {
    const [bx, by, bw, bh] = F.question.bub;
    const lead = s.lead ? box(s.inner, "abs anton", { left: X0, width: WIDE, top: F.question.lead, height: 130, lineHeight: "130px", textAlign: "center", color: "#F2C230" }) : null;
    if (lead) fitLine(inLine(lead, s.lead), 120, 60, WIDE - 40);
    const bub = box(s.inner, "chip", { left: bx, top: by, width: bw, height: bh, borderRadius: 36, transformOrigin: "50% 100%" });
    box(bub, "abs", { left: bw / 2 - 54, top: bh - 48, width: 70, height: 70, background: "#FFFDF6", borderRight: "5px solid #1E1A16", borderBottom: "5px solid #1E1A16", transform: "rotate(45deg)" });
    const words = box(bub, "abs anton", { left: 0, top: 0, width: bw - 10, height: bh - 10, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", lineHeight: 1.12, color: "#1E1A16" });
    const lines = s.lines.map((text) => box(words, "", { whiteSpace: "nowrap" }, text));
    /* the lines are fitted to the width only, so a low bubble (the wide frame) starts them at a size its height holds */
    let size = Math.min(200, Math.floor((bh - 30) / (1.12 * lines.length)));
    lines.forEach((line) => { size = Math.min(size, fitLine(line, size, 62, bw - 100)); });
    lines.forEach((line) => { line.style.fontSize = size + "px"; });
    const tBub = or(s.bubble_t, s.t0 + 0.6);
    /* with shell_t the bubble comes first with three dots in it, as someone about to speak, and the words take the
       place of the dots at bubble_t */
    const tShell = typeof s.shell_t === "number" && s.shell_t < tBub ? s.shell_t : null, tIn = tShell === null ? tBub : tShell;
    hidden([bub, ...lines].concat(lead ? [lead] : []));
    if (lead) rise(lead, or(s.lead_t, s.t0 + 0.15), { y: 40 });
    tl.fromTo(bub, { autoAlpha: 0, scale: 0.7 }, { autoAlpha: 1, scale: 1, duration: 0.34, ease: "back.out(1.7)" }, tIn);
    let dots = null;
    if (tShell !== null) {
      dots = box(bub, "abs", { left: bw / 2 - 155, top: bh / 2 - 55, width: 300, height: 100 });
      const each = [0, 1, 2].map((k) => box(dots, "abs", { left: k * 110, top: 15, width: 70, height: 70, borderRadius: "50%", background: "#1E1A16" }));
      hidden(each);
      each.forEach((dot, k) => pop(dot, tShell + 0.3 + k * 0.16, 0.2));
      tl.to(dots, { autoAlpha: 0, scale: 0.6, duration: 0.1, ease: "power2.in" }, tBub - 0.1);
      tl.fromTo(bub, { scale: 1 }, { scale: GROW, duration: 0.15, ease: "power2.out", yoyo: true, repeat: 1, immediateRender: false }, tBub);
      dots.dataset.swell = 1.25;
    }
    lines.forEach((line, n) => tl.fromTo(line, { autoAlpha: 0, scale: 1.35 }, { autoAlpha: 1, scale: 1, duration: 0.18, ease: "back.out(2.2)" },
      or((s.lines_t || [])[n], tBub + 0.4 + n * 0.35)));
    beats(s, (at) => (at >= tBub + 0.4 ? bub : dots && at >= tShell + 0.9 && at < tBub - 0.5 ? dots : lead));
  },

  /* the country as a paper cut-out, with one to three places marked as they are named. The plan only names the
     places: every shape, pin and position is in SPEC.map, which code makes from the geo file */
  map(s) {
    /* the name chips take the right of the safe width and the map the left of it, as tall as that leaves room for.
       In a vertical frame the source's label runs along the bottom under both. In a wide frame the heading and the
       map share the left half, and the label closes the column of chips, so the map keeps the full height */
    const M = F.map, CHIP = M.chip, CX = EDGE + REACH - CHIP, L0 = M.side ? EDGE : 60;
    const label = s.label ? box(s.inner, "label", { left: EDGE, top: 0 }, s.label) : null;
    if (label && M.side) Object.assign(label.style, { left: CX + "px", maxWidth: CHIP + "px" });
    const base = label ? M.foot - label.offsetHeight : M.foot;
    if (label) label.style.top = base + "px";
    const room = M.side ? M.foot - M.top : base - 24 - M.top;
    const G = SPEC.map, H = Math.min(M.tallest, room, (CX - 14 - L0) * G.h / G.w), k = H / G.h, W = Math.round(G.w * k), T = M.top + (room - H) / 2;
    const L = M.side ? Math.round((L0 + CX - 14 - W) / 2) : L0;
    const head = box(s.inner, "abs anton", { left: EDGE, top: M.head, whiteSpace: "nowrap", color: "#F5EFDF" }, s.heading);
    fitLine(head, 92, 38, M.headW);
    const art = draw(s.inner, "svg", { viewBox: `0 0 ${G.w} ${G.h}`, width: W, height: H });
    Object.assign(art.style, { position: "absolute", left: L + "px", top: T + "px", overflow: "visible", transformOrigin: "50% 50%" });
    draw(art, "path", { d: G.land, fill: "#0F3F3C", transform: "translate(7 9)" });          // a flat shadow
    draw(art, "path", { d: G.land, fill: "#F5EFDF", stroke: "#CDBF9C", "stroke-width": 0.8, "stroke-linejoin": "round" });
    const lines = draw(s.inner, "svg", { viewBox: `0 0 ${F.frame[0]} ${F.frame[1]}`, width: F.frame[0], height: F.frame[1] });
    Object.assign(lines.style, { position: "absolute", left: 0, top: 0 });
    const made = s.places.map((p, n) => {
      const g = G.places[p.name];
      if (!g) throw new Error("the map has no shape for " + p.name);
      const x = L + g.x * k, y = T + g.y * k;
      const fill = g.d ? draw(art, "path", { d: g.d, fill: "#F2C230", stroke: "#1E1A16", "stroke-width": 1.6, "stroke-linejoin": "round" }) : null;
      const chip = box(s.inner, "chip", { left: CX, top: 0, width: CHIP });
      const name = box(chip, "abs anton", { left: 22, top: 14, whiteSpace: "nowrap" }, p.name);
      let size = 58;                                       // one line down to 40 px, and a longer name takes two
      name.style.fontSize = size + "px";
      while (name.offsetWidth > CHIP - 44 && size > 40) { size -= 1; name.style.fontSize = size + "px"; }
      if (name.offsetWidth > CHIP - 44) {
        Object.assign(name.style, { whiteSpace: "normal", width: CHIP - 44 + "px", height: "100px" });
        fit(name, 44, 28);
        name.style.height = "auto";
      }
      let tall = 14 + name.offsetHeight + 14;
      if (p.note) {
        const note = box(chip, "abs cour", { left: 22, top: tall - 8, width: CHIP - 44, height: 76, lineHeight: 1.22, color: "#5E4A33" }, p.note);
        fit(note, 28, 20);
        note.style.height = "auto";                        // a one-line note does not leave a gap under it
        tall += note.offsetHeight + 4;
      }
      chip.style.height = tall + "px";
      const pin = box(s.inner, "abs", g.pin
        ? { left: x - 19, top: y - 19, width: 38, height: 38, borderRadius: "50%", background: "#D9232F", border: "6px solid #1E1A16", boxSizing: "border-box" }
        : { left: x - 9, top: y - 9, width: 18, height: 18, borderRadius: "50%", background: "#1E1A16" });
      return { p, x, y, fill, chip, pin, tall, want: y - tall / 2, t: or(p.in_t, Math.min(s.t1 - 0.5, s.t0 + 0.7 + n * (s.t1 - s.t0 - 0.7) / s.places.length)) };
    });
    /* the name chips stand in a column beside the map, each as near its place as the others allow */
    const column = made.slice().sort((a, b) => a.want - b.want);
    let floor = M.floor;
    column.forEach((m) => { m.top = Math.max(m.want, floor); floor = m.top + m.tall + 18; });
    let roof = base - 28;
    column.slice().reverse().forEach((m) => { m.top = Math.min(m.top, roof - m.tall); roof = m.top - 18; });
    hidden([head, art].concat(label ? [label] : []));
    rise(head, s.t0 + 0.05, { y: 40 });
    tl.fromTo(art, { autoAlpha: 0, scale: 1.07, y: 30 }, { autoAlpha: 1, scale: 1, y: 0, duration: 0.5, ease: "power3.out" }, s.t0 + 0.1);
    if (label) rise(label, s.t0 + 0.5, { y: 30 });
    made.forEach((m) => {
      m.chip.style.top = m.top + "px";
      const to = { x: CX, y: m.top + m.tall / 2 }, far = Math.hypot(to.x - m.x, to.y - m.y);
      const line = draw(lines, "line", { x1: m.x, y1: m.y, x2: to.x, y2: to.y, stroke: "#1E1A16", "stroke-width": 5, "stroke-linecap": "round" });
      line.style.strokeDasharray = far; line.style.strokeDashoffset = far;
      hidden([m.chip, m.pin, line].concat(m.fill ? [m.fill] : []));     // a round-ended line of no length is a dot
      tl.set(line, { autoAlpha: 1 }, m.t + 0.08);
      if (m.fill) tl.to(m.fill, { autoAlpha: 1, duration: 0.22, ease: "power1.out" }, m.t);
      pop(m.pin, m.t, 2.4);
      tl.fromTo(line, { strokeDashoffset: far }, { strokeDashoffset: 0, duration: 0.2, ease: "power2.out", immediateRender: false }, m.t + 0.08);
      rise(m.chip, m.t + 0.2, { x: -40 });
      m.pin.dataset.swell = 1.5;
    });
    /* a beat on a map: the pins that have landed swell */
    beats(s, (at) => made.filter((m) => m.t + 0.4 <= at).map((m) => m.pin));
  },

  /* a line graph of one source's own numbers. The scale always starts at zero, so a small change looks small.
     The line is drawn point by point, each as the narrator reaches it */
  graph(s) {
    /* in a vertical frame the source's label sits under the graph; in a wide one it stands at the top right, beside
       the title, so the graph keeps the height of the frame */
    const R = F.graph;
    const title = box(s.inner, "abs anton", { left: EDGE, top: R.title, whiteSpace: "nowrap", color: "#1E1A16" }, s.title);
    fitLine(title, 92, 38, R.headW);
    const unit = s.unit ? box(s.inner, "abs cour", { left: EDGE + 2, top: R.unit, whiteSpace: "nowrap", color: "#5E4A33" }, s.unit) : null;
    if (unit) fitLine(unit, 36, 24, R.headW - 4);
    const label = box(s.inner, "label", { left: EDGE, top: 0, background: "#1E1A16", color: "#F5EFDF" }, s.label);
    /* beside the title, the label takes the width the title leaves, and a label that wraps onto a third line pushes
       the card down: the scale and the years under it move up by as much, so they stay inside the card */
    let drop = 0;
    if (R.side) {
      label.style.maxWidth = Math.min(R.labelW, REACH - title.offsetWidth - 48) + "px";
      Object.assign(label.style, { left: EDGE + REACH - label.offsetWidth + "px", top: R.title + "px" });
      drop = Math.max(0, R.title + label.offsetHeight + 22 - R.card);
    } else label.style.top = R.foot - label.offsetHeight + "px";
    const card = box(s.inner, "src", { left: EDGE, top: R.card + drop, width: REACH, height: R.side ? R.foot - R.card - drop : R.foot - label.offsetHeight - 32 - R.card });
    const n = s.points.length, IN = REACH - 10, GX0 = 120, GX1 = IN - 106, Y0 = R.Y0, Y1 = R.Y1 - drop;   // IN: the card inside its border
    const values = s.points.map((p) => parseFloat(p.value.replace(/[^0-9.-]/g, "")));
    if (values.some((v) => !Number.isFinite(v))) throw new Error("a graph value is not a number");
    const lo = Math.min(0, ...values), hi = Math.max(0, ...values) > lo ? Math.max(0, ...values) : lo + 1;
    const at = values.map((v, i) => ({ x: GX0 + (GX1 - GX0) * i / (n - 1), y: Y1 - (v - lo) / (hi - lo) * (Y1 - Y0) }));
    const zero = Y1 - (0 - lo) / (hi - lo) * (Y1 - Y0);
    box(card, "abs", { left: 86, top: zero - 2, width: IN - 86 - 40, height: 4, background: "#1E1A16" });
    box(card, "abs cour", { left: 30, top: zero - 20, width: 44, textAlign: "right", fontSize: 32, lineHeight: "40px", color: "#1E1A16" }, "0");
    const art = draw(card, "svg", { viewBox: `0 0 ${IN} ${R.art - drop}`, width: IN, height: R.art - drop });
    Object.assign(art.style, { position: "absolute", left: 0, top: 0 });
    const path = draw(art, "path", { d: "M" + at.map((a) => a.x + " " + a.y).join("L"), fill: "none", stroke: "#D9232F", "stroke-width": 9, "stroke-linejoin": "round", "stroke-linecap": "round" });
    const run = [0];
    at.forEach((a, i) => { if (i) run.push(run[i - 1] + Math.hypot(a.x - at[i - 1].x, a.y - at[i - 1].y)); });
    const far = run[n - 1];
    path.style.strokeDasharray = far; path.style.strokeDashoffset = far;
    const room = Math.min((GX1 - GX0) / (n - 1) - 10, 280);     // each point's words stay inside its own column
    const made = s.points.map((p, i) => {
      const a = at[i];
      const tick = box(card, "abs cour", { top: R.tick - drop, whiteSpace: "nowrap", color: "#1E1A16" }, p.x);
      fitLine(tick, 30, 20, room - 14); tick.style.left = a.x - tick.offsetWidth / 2 + "px";
      const dot = box(card, "abs", { left: a.x - 15, top: a.y - 15, width: 30, height: 30, borderRadius: "50%", background: "#D9232F", border: "6px solid #1E1A16", boxSizing: "border-box" });
      const value = box(card, "abs anton", { whiteSpace: "nowrap", lineHeight: 1.16, padding: "0 8px", background: "#FFFDF6", color: "#1E1A16" }, p.value);
      fitLine(value, 48, 26, room);
      /* the number sits above its point, on the side the line does not come from; in a dip it goes underneath */
      const wide = value.offsetWidth, high = value.offsetHeight;
      const left = i > 0 && at[i - 1].y < a.y, right = i < n - 1 && at[i + 1].y < a.y;
      const under = left && right && a.y + 26 + high < zero - 8;
      const x = left && right ? a.x - wide / 2 : left ? a.x - 12 : right ? a.x + 12 - wide : a.x - wide / 2;
      value.style.left = Math.max(8, Math.min(IN - 8 - wide, x)) + "px";
      value.style.top = (under ? a.y + 26 : a.y - 26 - high) + "px";
      dot.dataset.swell = 1.5;
      return { dot, value, t: or(p.in_t, Math.min(s.t1 - 0.5, s.t0 + 0.6 + i * (s.t1 - s.t0 - 1.4) / n)) };
    });
    hidden([title, card, label, path, ...made.flatMap((m) => [m.dot, m.value])].concat(unit ? [unit] : []));
    tl.set(path, { autoAlpha: 1 }, made[0].t);
    rise(title, s.t0 + 0.05, { y: 40 });
    if (unit) rise(unit, s.t0 + 0.15, { y: 30 });
    rise(card, s.t0 + 0.1, { y: 50 });
    rise(label, s.t0 + 0.5, { y: 30 });
    made.forEach((m, i) => {
      if (i) {
        const took = Math.max(0.05, Math.min(0.45, m.t - made[i - 1].t));
        tl.fromTo(path, { strokeDashoffset: far - run[i - 1] }, { strokeDashoffset: far - run[i], duration: took, ease: "none", immediateRender: false }, m.t - took);
      }
      pop(m.dot, m.t);
      rise(m.value, m.t + 0.05, { y: 16 });
    });
    /* a beat on a graph: the points that have landed swell */
    beats(s, (at) => made.filter((m) => m.t + 0.4 <= at).map((m) => m.dot));
  },

  /* the recap: a heading, then one row for each source, each landing as the narrator reaches it, then the follow
     line. A plan that gives no times has its rows spread over the scene. One or two rows are taller than three, so
     the board fills the frame either way (the plan check allows their rules more words: see spec.py) */
  sources(s) {
    /* a vertical frame stacks the rows under the heading; a wide one stands them side by side as columns */
    const S = F.sources, n = s.items.length, HIGH = S.row ? S.high : n > 2 ? 296 : 380, GAP = S.gap;
    const top = S.row ? S.mid - (150 + GAP + HIGH) / 2 : S.mid - (150 + n * (HIGH + GAP) - GAP) / 2;
    const RW = S.row ? (WIDE - (n - 1) * GAP) / n : WIDE;
    const bar = box(s.inner, "abs", { left: X0, top, width: WIDE, height: 150, background: "#1E1A16", boxShadow: "0 14px 34px rgba(20,14,8,.35)" });
    const head = box(bar, "abs anton", { top: 0, height: 150, lineHeight: "156px", whiteSpace: "nowrap", color: "#F5EFDF" });
    const mark = marked(head, s.head, s.mark);
    if (mark) mark.className = "";                           // on the dark bar the marked words turn yellow instead
    /* one line down to 48 px. A longer heading takes two lines, and may then go down to 36 px */
    let size = 72;
    head.style.fontSize = size + "px";
    while (head.offsetWidth > WIDE - 60 && size > 48) { size -= 1; head.style.fontSize = size + "px"; }
    if (head.offsetWidth > WIDE - 60) {
      Object.assign(head.style, { whiteSpace: "normal", width: WIDE - 60 + "px", height: "138px", lineHeight: "1.1", textAlign: "center" });
      fit(head, 60, 36);
      head.style.height = "auto"; head.style.top = (150 - head.offsetHeight) / 2 + 3 + "px";
    }
    head.style.left = (WIDE - head.offsetWidth) / 2 + "px";
    const rows = s.items.map((item, k) => {
      const row = box(s.inner, "src", S.row ? { left: X0 + k * (RW + GAP), top: top + 150 + GAP, width: RW, height: HIGH }
        : { left: X0, top: top + 150 + GAP + k * (HIGH + GAP), width: WIDE, height: HIGH });
      const lab = box(row, "abs lab", { left: 28 }, item.label);
      credit(lab, RW - 66, S.lines);
      lab.style.top = HIGH - 10 - 16 - lab.offsetHeight + "px";
      fit(box(row, "abs rule", { left: 28, top: 18, width: RW - 66, height: HIGH - 10 - 16 - lab.offsetHeight - 18 - 10, lineHeight: 1.12 }, item.rule), n > 2 ? 64 : 84, 40);
      return row;
    });
    const spread = (s.t1 - s.t0 - 1.2) / (n + 1);
    hidden([bar, ...rows]);
    tl.fromTo(bar, { autoAlpha: 0, scale: 0.86, y: -40 }, { autoAlpha: 1, scale: 1, y: 0, duration: 0.3, ease: "power3.out" }, s.t0 + 0.15);
    rows.forEach((row, k) => landWide(row, or(s.items[k].in_t, s.t0 + 0.4 + k * spread), k % 2 ? { rotation: 3 } : {}));
    /* a beat on the recap: the rows that have landed swell in turn */
    beats(s, (at, k) => {
      const up = rows.filter((row, n) => or(s.items[n].in_t, s.t0 + 0.4 + n * spread) + 0.4 <= at);
      return up.length ? up[k % up.length] : at >= s.t0 + 0.6 ? bar : null;
    });
    if (mark) tl.to(mark, { color: "#F2C230", duration: 0.3 }, or(s.mark_t, s.t0 + 0.5));
    if (typeof s.follow_t === "number") {
      tl.fromTo(fol, { autoAlpha: 0, x: -40 }, { autoAlpha: 1, x: 0, duration: 0.24, ease: "power3.out" }, s.follow_t);
      /* under the ending the follow line stays to the last frame: it has only just been read */
      if ((SPEC.scenes[s.i + 1] || {}).kind !== "end") tl.to(fol, { autoAlpha: 0, duration: 0.2 }, s.t1 - 0.2);
    }
  },

  /* the ending: the route finishes, the pin drops, and the last words stay to the final frame */
  end(s) {
    const E = F.end, [ux, uy, uw, uh] = E.bub, [rx, ry, rw, rh] = E.bar;
    const bub = box(s.inner, "chip", { left: ux, top: uy, width: uw, height: uh, borderRadius: 36 });
    const words = box(bub, "abs anton", { left: 0, top: 0, width: uw - 10, height: uh - 10, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", lineHeight: 1.12 });
    const lines = s.bubble.split("\n").map((text) => box(words, "", { whiteSpace: "nowrap" }, text));
    let size = 120;
    lines.forEach((line) => { size = Math.min(size, fitLine(line, size, 55, uw - 80)); });
    lines.forEach((line) => { line.style.fontSize = size + "px"; });
    box(bub, "abs", { left: uw / 2 - 40, top: uh - 42, width: 60, height: 60, background: "#FFFDF6", borderRight: "5px solid #1E1A16", borderBottom: "5px solid #1E1A16", transform: "rotate(45deg)" });
    hidden(bub);
    tl.set(city.state, { p: 0.86, pull: 0.5, pin: 0, lift: F.town.endLift }, s.t0 - 0.17);
    tl.to(city.state, { p: 1, pull: 0.72, duration: 0.6, ease: "power2.out" }, s.t0);
    tl.to(city.state, { pull: 0.8, duration: Math.max(0.1, s.t1 - s.t0 - 0.6), ease: "none" }, s.t0 + 0.6);
    tl.to(city.state, { pin: 1, duration: 0.4, ease: "bounce.out" }, s.t0 + 0.13);
    tl.fromTo(bub, { autoAlpha: 0, scale: 0.7, y: 80 }, { autoAlpha: 1, scale: 1, y: 0, duration: 0.3, ease: "back.out(1.7)" }, s.t0 + 0.23);
    if (s.bar) {
      const bar = box(s.inner, "abs anton", { left: rx, top: ry, width: rw, height: rh, background: "#F2C230", color: "#1E1A16", border: "5px solid #1E1A16", boxSizing: "border-box", textAlign: "center", lineHeight: rh - 4 + "px", borderRadius: 10, whiteSpace: "nowrap" });
      fitLine(inLine(bar, s.bar), E.barMax, 58, rw - 60);
      hidden(bar);
      tl.fromTo(bar, { autoAlpha: 0, scaleX: 0.6 }, { autoAlpha: 1, scaleX: 1, duration: 0.26, ease: "back.out(1.5)" }, s.t0 + 0.43);
    }
  },
};

/* a font only loads once something uses it, and the text is measured before it is shown, so each is asked for by name */
const fonts = await Promise.all(["400 20px Anton", "800 20px Mont", "700 20px Cour"].map((f) => document.fonts.load(f))
  .concat(document.fonts.load("700 20px Peso", "\u20b1")));   // the peso sign of the typewriter lines (see scenes.css)
if (fonts.some((got) => !got.length)) throw new Error("a font did not load");
await document.fonts.ready; await logo.decode();
/* a caption never swells or drifts, so in a vertical frame its plate may take EDGE to EDGE + REACH (PLATE). In a wide
   frame a line wider than PLATE is too long for the eye to take in at once, so it is set smaller. A long line is set smaller to fit:
   38 px holds any line the caption maker keeps whole, and the sizes under that are for one very long word, which is
   better small than no film at all */
capText.forEach((text) => fitLine(text, 56, 30, PLATE));
scenes.forEach((s) => build[s.kind](s));
if (misfits.length) throw new Error("text does not fit its box: " + misfits.join(" | "));

/* every scene drifts and grows a little for as long as it is on screen, so no stretch of the film is a still frame.
   The timeline drives it like everything else, so a frame captured at any time is the same on every render */
scenes.forEach((s, n) => {
  const from = Math.max(0, s.t0 - 0.25), long = s.t1 - from, far = Math.min(18, 2.2 * long) * (n % 2 ? 1 : -1);
  tl.fromTo(s.drift, { y: -far, scale: 1 }, { y: far, scale: 1 + Math.min(0.03, 0.004 * long), duration: long, ease: "none" }, from);
});

/* scene changes: a colour panel crosses when the background changes; on the same background the old content lifts out */
/* the first scene is visible in the page itself, so the first frame never depends on a timeline step at time 0 */
scenes[0].root.style.visibility = "visible";
if (scenes[0].bg === "town") document.getElementById("gl").style.visibility = "visible";
SPEC.captions.forEach((c, n) => { if (c.on <= 0) capEls[n].style.visibility = "visible"; });
const showScene = (s, t) => { tl.set(s.root, { visibility: "visible" }, t); if (s.bg === "town") tl.set("#gl", { visibility: "visible" }, t); };
const hideScene = (s, t, next) => { tl.set(s.root, { visibility: "hidden" }, t); if (s.bg === "town" && next.bg !== "town") tl.set("#gl", { visibility: "hidden" }, t); };
scenes.forEach((s, n) => {
  const prev = scenes[n - 1];
  if (!prev) return showScene(s, 0);
  if (prev.bg === s.bg) {
    tl.to(prev.inner, { autoAlpha: 0, y: -80, duration: 0.2, ease: "power2.in" }, s.t0 - 0.2);
    hideScene(prev, s.t0, s); showScene(s, s.t0);
    return;
  }
  const t = s.t0 - 0.2;
  tl.set(wipeEl, { visibility: "visible", background: WIPE[s.bg], transformOrigin: "0 50%", scaleX: 0 }, t);
  tl.to(wipeEl, { scaleX: 1, duration: 0.2, ease: "power3.in" }, t);
  hideScene(prev, s.t0, s); showScene(s, s.t0);
  tl.set(wipeEl, { transformOrigin: "100% 50%" }, s.t0);
  tl.to(wipeEl, { scaleX: 0, duration: 0.2, ease: "power3.out" }, s.t0);
  tl.set(wipeEl, { visibility: "hidden" }, s.t0 + 0.21);
});
SPEC.captions.forEach((c, n) => { tl.set(capEls[n], { visibility: "visible" }, c.on); tl.set(capEls[n], { visibility: "hidden" }, c.off); });
tl.set({}, {}, TOTAL);

if (city) {
  const spans = scenes.filter((s) => s.bg === "town").map((s) => [s.t0 - 0.3, s.t1 + 0.3]);
  let last = -1;
  tl.eventCallback("onUpdate", () => {
    const t = tl.time();
    if (t !== last && spans.some(([a, b]) => t >= a && t <= b)) { last = t; city.draw(); }
  });
  city.draw();
}
const root = gsap.timeline({ paused: true });
root.fromTo(tl, { time: 0 }, { time: TOTAL, duration: TOTAL, ease: "none", immediateRender: true }, 0);
window.__film = { tl, scenes: SPEC.scenes };
window.__timelines = window.__timelines || {}; window.__timelines[SPEC.id] = root;
window.__hfTimelinesBuilding = false; window.dispatchEvent(new Event("hf-timelines-built"));
document.documentElement.dataset.scenes = "ok";
} catch (e) {
  document.documentElement.dataset.scenesError = String(e && e.message || e).slice(0, 600);
  throw e;
}
