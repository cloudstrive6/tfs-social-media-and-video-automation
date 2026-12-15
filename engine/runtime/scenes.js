/* Scene templates: a small set of fixed layouts, filled from window.SPEC and timed to the voice.
   Every time in the spec is in seconds from the start of the film. Nothing here decides what a scene says:
   the plan gives the words, and this file only lays them out and moves them. */
import * as THREE from "three";
window.__hfTimelinesBuilding = true;
const SPEC = window.SPEC, TOTAL = SPEC.duration;
const stage = document.getElementById("stage");
const WIPE = { town: "#D9232F", cork: "#D9232F", paper: "#1F5F5B", teal: "#F2C230" };
const BG = { hook: "town", end: "town", doc_list: "cork", quote: "cork", cards: "paper", question: "teal", sources: "teal" };
const px = (v) => (typeof v === "number" ? v + "px" : v);
const UNITLESS = new Set(["lineHeight", "opacity", "zIndex", "fontWeight"]);

function box(parent, cls, css = {}, text) {
  const d = document.createElement("div");
  if (cls) d.className = cls;
  for (const [k, v] of Object.entries(css)) d.style[k] = UNITLESS.has(k) ? v : px(v);
  if (text !== undefined) d.textContent = text;
  parent.appendChild(d);
  return d;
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

/* ---------- the town: a made-up white town, one route, one pin. Seeded, so every render is the same ---------- */
function town(canvas) {
  let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.setSize(1080, 1920, false); renderer.setClearColor(0xE9E1CC);
  const scene = new THREE.Scene(); scene.fog = new THREE.Fog(0xE9E1CC, 70, 150);
  const cam = new THREE.PerspectiveCamera(38, 1080 / 1920, 0.1, 400);
  scene.add(new THREE.AmbientLight(0xffffff, 1.25));
  const sun = new THREE.DirectionalLight(0xfff1d6, 1.9); sun.position.set(-30, 60, 20); scene.add(sun);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), new THREE.MeshLambertMaterial({ color: 0xD9CFB6 }));
  ground.rotation.x = -Math.PI / 2; scene.add(ground);
  const WP = [[-8, 20], [-8, 4], [4, 4], [4, -16], [16, -16], [16, -36]];
  const onRoute = (x, z) => WP.some((p, i) => i && Math.abs(x - (p[0] + WP[i - 1][0]) / 2) < Math.abs(p[0] - WP[i - 1][0]) / 2 + 3
    && Math.abs(z - (p[1] + WP[i - 1][1]) / 2) < Math.abs(p[1] - WP[i - 1][1]) / 2 + 3);
  const mat = (c) => new THREE.MeshLambertMaterial({ color: c });
  const white = mat(0xFFFDF6), cream = mat(0xF1E8D2), green = mat(0x9DB78E);
  for (let gx = -44; gx <= 44; gx += 12) for (let gz = -84; gz <= 36; gz += 12) {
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
  const tube = new THREE.Mesh(new THREE.TubeGeometry(curve, 400, 0.75, 8, false), new THREE.MeshBasicMaterial({ color: 0x1F5F5B }));
  tube.scale.y = 0.35; scene.add(tube);
  const dot = new THREE.Mesh(new THREE.SphereGeometry(1.25, 20, 14), new THREE.MeshBasicMaterial({ color: 0x1F5F5B })); scene.add(dot);
  const pin = new THREE.Group(); const red = mat(0xD9232F);
  const head = new THREE.Mesh(new THREE.SphereGeometry(2.1, 24, 16), red); head.position.y = 6.2; pin.add(head);
  const cone = new THREE.Mesh(new THREE.ConeGeometry(1.5, 4.6, 20), red); cone.rotation.x = Math.PI; cone.position.y = 2.5; pin.add(cone);
  pin.position.set(16, 0, -36); scene.add(pin);
  const state = { p: 0.02, pin: 0, pull: 0.55 };          // route drawn 0..1, pin drop 0..1, camera pull-back 0..1
  const draw = () => {
    const p = Math.min(1, Math.max(0.001, state.p));
    tube.geometry.setDrawRange(0, Math.floor(400 * p) * 8 * 6);
    const at = curve.getPointAt(p); dot.position.copy(at); dot.position.y = 0.9;
    pin.visible = state.pin > 0; pin.position.y = (1 - state.pin) * 26; pin.scale.setScalar(0.6 + 0.4 * state.pin);
    const look = at.clone().lerp(new THREE.Vector3(8, 0, -22), state.pull);
    cam.position.set(look.x - 9 + 6 * state.pull, 60 + 50 * state.pull, look.z + 27 + 22 * state.pull);
    cam.lookAt(look.x, 0, look.z - 6);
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
  return { ...s, i, bg, root, inner: box(root, "in") };
});
const usesTown = scenes.some((s) => s.bg === "town");
let city = null;
if (usesTown) {
  const canvas = document.createElement("canvas");
  canvas.id = "gl"; canvas.width = 1080; canvas.height = 1920; canvas.style.visibility = "hidden";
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
const rise = (node, t, from = { y: 26 }) => tl.fromTo(node, { autoAlpha: 0, ...from },
  { autoAlpha: 1, x: 0, y: 0, duration: 0.24, ease: "power3.out" }, t);
const pop = (node, t, from = 0.5) => tl.fromTo(node, { autoAlpha: 0, scale: from },
  { autoAlpha: 1, scale: 1, duration: 0.3, ease: "back.out(1.7)" }, t);
const or = (value, fallback) => (typeof value === "number" ? value : fallback);

const build = {
  /* the opening: big words on the first frame, over the town. A sample card can land under them */
  hook(s) {
    const chip = box(s.inner, "chip", { left: 90, top: 300, width: 900, height: 330 });
    const big = box(chip, "abs anton", { left: 0, top: 34, whiteSpace: "nowrap", lineHeight: "220px" }, s.big);
    fitLine(big, 210, 90, 840); big.style.left = (900 - big.offsetWidth) / 2 + "px";
    if (s.small) fitLine(inLine(box(chip, "abs cour", { left: 0, width: 900, top: 262, textAlign: "center", color: "#5E4A33" }), s.small), 34, 22, 840);
    tl.fromTo(chip, { autoAlpha: 1, scale: 1.12 }, { autoAlpha: 1, scale: 1, duration: 0.3, ease: "back.out(2)" }, s.t0);
    const turn = or(s.prop_t, s.t0 + (s.t1 - s.t0) * 0.5);
    if (s.prop) {
      const card = box(s.inner, "chip", { left: 210, top: 700, width: 660, height: 390, border: "5px solid #1E1A16", boxSizing: "border-box" });
      box(card, "abs", { left: 44, top: 120, width: 170, height: 200, background: "#D8CBAA", borderRadius: 10 });
      fitLine(box(card, "abs anton", { left: 44, top: 34, whiteSpace: "nowrap" }, s.prop.title), 64, 40, 560);
      box(card, "abs", { left: 250, top: 140, width: 340, height: 22, background: "#D8CBAA" });
      box(card, "abs", { left: 250, top: 190, width: 270, height: 22, background: "#D8CBAA" });
      box(card, "abs cour", { left: 250, top: 250, fontSize: 54, color: "#D9232F", letterSpacing: ".12em" }, "SAMPLE");
      hidden(card);
      tl.to(chip, { y: -110, scale: 0.74, duration: 0.3, ease: "power2.inOut" }, turn - 0.12);
      land(card, turn, { y: 240, rotation: 6 });
    }
    tl.fromTo(city.state, { p: 0.02, pin: 0, pull: 0.55 }, { p: 0.7, duration: s.t1 - s.t0, ease: "power1.inOut" }, s.t0);
    tl.to(city.state, { pull: 0.15, duration: turn - s.t0, ease: "power2.out" }, s.t0);
    tl.to(city.state, { pull: 0.5, duration: s.t1 - turn, ease: "power1.inOut" }, turn);
  },

  /* two or three documents, each pinned with its full label */
  doc_list(s) {
    const t = or(s.docs_t, s.t0 + 0.4);
    s.docs.forEach((label, n) => {
      const card = box(s.inner, "card", { left: 90, top: 470 + n * 230, width: 900, height: 170 });
      box(card, "pin", { left: 433, top: -14 });
      const text = box(card, "abs cour", { top: 64, whiteSpace: "nowrap", color: "#1E1A16" }, label);
      fitLine(text, 31, 22, 850); text.style.left = (900 - text.offsetWidth) / 2 + "px";
      hidden(card); land(card, t + n * 0.22, n % 2 ? { rotation: 4 } : {});
    });
  },

  /* a source's own words on a sheet, with part of them marked as they are said */
  quote(s) {
    const label = box(s.inner, "label", { left: 59, top: 300 }, s.label);
    fitLine(label, 37, 24, 962);
    const to = s.to ? box(s.inner, "label", { left: 59, top: 398 }, s.to) : null;
    if (to) fitLine(to, 29, 20, 962);
    const sheet = box(s.inner, "abs", { left: 92, top: 520, width: 896, height: 800, background: "#FFFDF6", boxShadow: "0 18px 34px rgba(30,18,8,.42)", transformOrigin: "50% 0" });
    const fold = box(sheet, "abs", { left: 0, top: 398, width: 896, height: 4, background: "#E4DAC2" });
    const words = box(sheet, "abs cour", { left: 64, top: 74, width: 768, height: 650, lineHeight: 1.3, color: "#1E1A16" });
    const mark = marked(words, "“" + s.quote + "”", s.mark);
    fit(words, 63, 38);
    /* the times a plan leaves out are filled in, and none may come before the one it depends on */
    const tLabel = or(s.label_t, s.t0 + 0.1), tSheet = Math.max(tLabel, or(s.sheet_t, tLabel + 0.7));
    const tOpen = Math.max(tSheet + 0.3, or(s.open_t, tSheet + 0.6)), tMark = Math.max(tOpen + 0.3, or(s.mark_t, tOpen + 0.5));
    const tEnd = Math.max(tMark + 0.6, or(s.mark_end_t, s.t1 - 0.6));
    hidden([label, sheet, words].concat(to ? [to] : []));
    rise(label, tLabel, { y: 40 });
    if (to) rise(to, tLabel + 0.3, { x: -60 });
    tl.fromTo(sheet, { autoAlpha: 0, y: -90, scaleY: 0.5 }, { autoAlpha: 1, y: 0, scaleY: 0.5, duration: 0.3, ease: "back.out(1.4)" }, tSheet);
    tl.to(sheet, { scaleY: 1, duration: 0.3, ease: "power3.out" }, tOpen);
    tl.to(fold, { autoAlpha: 0, duration: 0.2 }, tOpen + 0.1);
    tl.to(words, { autoAlpha: 1, duration: 0.16 }, tOpen + 0.3);
    if (mark) tl.to(mark, { backgroundSize: "100% 100%", duration: tEnd - tMark, ease: "none" }, tMark);
    tl.to(sheet, { scale: 1.035, duration: 0.16, ease: "power2.out", yoyo: true, repeat: 1 }, tEnd + 0.05);
  },

  /* one or two source cards. The first is shown large, then steps aside when the second arrives */
  cards(s) {
    const made = s.cards.map((c, n) => {
      const card = box(s.inner, "src", { left: n ? 555 : 60, top: 520, width: 465, height: 620, transformOrigin: "0 0" });
      const lab = box(card, "abs lab", { left: 26, top: 28, width: 410, height: 112 }, c.label);
      fit(lab, 29, 20);
      box(card, "abs", { left: 26, top: 150, width: 408, height: 4, background: "#1E1A16" });
      const two = c.rules.length > 1;
      const rules = c.rules.map((text, k) => {
        const rule = box(card, "abs rule", { left: 26, top: two ? [186, 420][k] : 200, width: 410, height: two ? [220, 180][k] : 390 });
        const mark = marked(rule, text, k === 0 ? c.mark : null);
        fit(rule, 48, 30);
        return { rule, mark };
      });
      return { card, rules, c };
    });
    const [a, b] = made;
    hidden(made.map((m) => m.card));
    tl.set(a.card, { autoAlpha: 1, x: 133, y: -90, scale: 1.5 }, s.t0 + 0.01);
    if (b) {
      const t = b.c.in_t;
      tl.to(a.card, { x: 0, y: 0, scale: 1, duration: 0.26, ease: "power3.inOut" }, t - 0.4);
      land(b.card, t, { y: -50, rotation: 2 });
    }
    made.forEach(({ card, rules, c }, n) => {
      const shown = n ? c.in_t : s.t0;
      const times = rules.map((_, k) => or((c.rules_t || [])[k], shown));
      const first = Math.min(...times);
      if (first > shown + 0.5) {                           // grey lines stand in until the first words are said
        const lines = [215, 285, 355, 425, 495].map((top, k) => box(card, "line", { left: 26, top, width: [400, 360, 400, 300, 380][k] }));
        tl.set(lines, { scaleX: 0 }, 0);
        tl.to(lines, { scaleX: 1, duration: 0.5, ease: "power2.out" }, shown + 0.3);
        tl.to(lines, { autoAlpha: 0, duration: 0.2 }, first - 0.25);
      }
      rules.forEach(({ rule, mark }, k) => {
        if (times[k] > shown + 0.05) { hidden(rule); rise(rule, times[k]); }
        if (mark) tl.to(mark, { backgroundSize: "100% 100%", duration: 0.5, ease: "power1.inOut" }, or(c.mark_t, times[k] + 0.4));
      });
    });
  },

  /* the question to ask, word by word in a speech bubble */
  question(s) {
    const lead = s.lead ? box(s.inner, "abs anton", { left: 0, width: 1080, top: 300, textAlign: "center", fontSize: 120, color: "#F2C230" }, s.lead) : null;
    const bub = box(s.inner, "abs", { left: 90, top: 470, width: 900, height: 620, background: "#F5EFDF", borderRadius: 70, transformOrigin: "50% 100%" });
    box(bub, "abs", { left: 400, top: 600, width: 0, height: 0, borderLeft: "50px solid transparent", borderRight: "50px solid transparent", borderTop: "84px solid #F5EFDF" });
    const words = box(bub, "abs anton", { left: 0, top: 0, width: 900, height: 620, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", lineHeight: 1.08, color: "#1E1A16" });
    const lines = s.lines.map((text) => box(words, "", { whiteSpace: "nowrap" }, text));
    let size = 150;
    lines.forEach((line) => { size = Math.min(size, fitLine(line, size, 70, 800)); });
    lines.forEach((line) => { line.style.fontSize = size + "px"; });
    const tBub = or(s.bubble_t, s.t0 + 0.6);
    hidden([bub, ...lines].concat(lead ? [lead] : []));
    if (lead) rise(lead, or(s.lead_t, s.t0 + 0.15), { y: 40 });
    tl.fromTo(bub, { autoAlpha: 0, scale: 0.4 }, { autoAlpha: 1, scale: 1, duration: 0.34, ease: "back.out(1.7)" }, tBub);
    lines.forEach((line, n) => tl.fromTo(line, { autoAlpha: 0, scale: 1.35 }, { autoAlpha: 1, scale: 1, duration: 0.18, ease: "back.out(2.2)" },
      or((s.lines_t || [])[n], tBub + 0.4 + n * 0.35)));
  },

  /* every source on one card, held long enough to read, with the follow line */
  sources(s) {
    const n = s.items.length;
    const card = box(s.inner, "abs", { left: 50, top: 270 + (3 - n) * 152, width: 980, height: 238 + n * 304, background: "#F5EFDF", transformOrigin: "50% 50%" });
    box(card, "abs", { left: 28, top: 28, width: 924, height: 190, background: "#1E1A16" });
    const head = box(card, "abs anton", { top: 28, height: 190, lineHeight: "196px", whiteSpace: "nowrap", color: "#F5EFDF" });
    marked(head, s.head, s.mark);
    head.querySelectorAll(".mark").forEach((m) => { m.className = ""; m.style.color = "#F2C230"; });
    fitLine(head, 66, 36, 880); head.style.left = (980 - head.offsetWidth) / 2 + "px";
    s.items.forEach((item, k) => {
      const row = box(card, "src", { left: 28, top: 246 + k * 304, width: 924, height: 276 });
      fit(box(row, "abs rule", { left: 24, top: 22, width: 866, height: 170, lineHeight: 1.1 }, item.rule), 60, 34);
      fitLine(box(row, "abs lab", { left: 24, top: 206, whiteSpace: "nowrap" }, item.label), 34, 22, 866);
    });
    hidden(card);
    tl.fromTo(card, { autoAlpha: 0, scale: 0.86, y: 60 }, { autoAlpha: 1, scale: 1, y: 0, duration: 0.3, ease: "power3.out" }, s.t0 + 0.2);
    if (typeof s.follow_t === "number") {
      tl.fromTo(fol, { autoAlpha: 0, x: -40 }, { autoAlpha: 1, x: 0, duration: 0.24, ease: "power3.out" }, s.follow_t);
      tl.to(fol, { autoAlpha: 0, duration: 0.2 }, s.t1 - 0.2);
    }
  },

  /* the ending: the route finishes, the pin drops, and the last words stay to the final frame */
  end(s) {
    const bub = box(s.inner, "chip", { left: 110, top: 230, width: 860, height: 420, borderRadius: 60 });
    const words = box(bub, "abs anton", { left: 0, top: 0, width: 860, height: 392, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", lineHeight: 1.12 });
    const lines = s.bubble.split("\n").map((text) => box(words, "", { whiteSpace: "nowrap" }, text));
    let size = 120;
    lines.forEach((line) => { size = Math.min(size, fitLine(line, size, 60, 780)); });
    lines.forEach((line) => { line.style.fontSize = size + "px"; });
    box(bub, "abs", { left: 380, top: 392, width: 0, height: 0, borderLeft: "44px solid transparent", borderRight: "44px solid transparent", borderTop: "70px solid #F5EFDF" });
    hidden(bub);
    tl.set(city.state, { p: 0.86, pull: 0.5, pin: 0 }, s.t0 - 0.17);
    tl.to(city.state, { p: 1, pull: 0.72, duration: 0.6, ease: "power2.out" }, s.t0);
    tl.to(city.state, { pin: 1, duration: 0.4, ease: "bounce.out" }, s.t0 + 0.13);
    tl.fromTo(bub, { autoAlpha: 0, scale: 0.5, y: 80 }, { autoAlpha: 1, scale: 1, y: 0, duration: 0.3, ease: "back.out(1.7)" }, s.t0 + 0.23);
    if (s.bar) {
      const bar = box(s.inner, "abs anton", { left: 70, top: 1150, width: 940, height: 200, background: "#F2C230", color: "#1E1A16", textAlign: "center", lineHeight: "206px", borderRadius: 10, whiteSpace: "nowrap" });
      fitLine(inLine(bar, s.bar), 150, 70, 880);
      hidden(bar);
      tl.fromTo(bar, { autoAlpha: 0, scaleX: 0.2 }, { autoAlpha: 1, scaleX: 1, duration: 0.26, ease: "back.out(1.5)" }, s.t0 + 0.43);
    }
  },
};

/* a font only loads once something uses it, and the text is measured before it is shown, so each is asked for by name */
const fonts = await Promise.all(["400 20px Anton", "800 20px Mont", "700 20px Cour"].map((f) => document.fonts.load(f)));
if (fonts.some((got) => !got.length)) throw new Error("a font did not load");
await document.fonts.ready; await logo.decode();
capText.forEach((text) => fitLine(text, 56, 38, 1000));
scenes.forEach((s) => build[s.kind](s));
if (misfits.length) throw new Error("text does not fit its box: " + misfits.join(" | "));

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
