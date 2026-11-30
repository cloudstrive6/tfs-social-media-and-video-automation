/* TFS "Built to Fail" atlas runtime. Builds a whole video from window.SPEC and registers ONE paused GSAP
 * timeline under window.__timelines[SPEC.id] for HyperFrames to seek frame by frame. Deterministic: no clocks,
 * no randomness.
 *
 * SPEC = {id, width, height, duration, geo: {world:"<path d>", ph:"<d>", phProv:"<d>", nz:"<d>", views:{name:[x,y,w,h]}},
 *         shots: [{t0, t1, k, ...}], words: [{w, t0, t1, brk}]}
 * Shot kinds: map, bigtext, title, doc, cards, bars, timeline, compare, seats, split, broll; the v3 blocks (globe,
 * checklist, linechart, barchart, waffle, balance, dates, media, and a `stamp` on any shot) live in atlas_blocks.js
 * and per-frame helpers in atlas_lib.js, both loaded before this file. Caption words with `key` get a filled box.
 */
(function () {
  const S = window.SPEC, W = S.width, H = S.height, V = H > W * 1.3;
  // safe area (2026-11-26 reviews: cards reached 89 to 98% of the width, under the like/comment/share strip): on a
  // vertical with SPEC.safe, content sits between 6% and 86% of the width. The approved v5 Short predates it.
  const SAFE = V && !!S.safe;
  const RIGHT = (n) => (SAFE ? 14 : n);
  const U = Math.min(W, H) / 1080 * (V ? 1.25 : 1.35);  // 1 unit = 1 px at 1080 short side; wide frames read from further away
  const px = (n) => `${Math.round(n * U)}px`;
  // whole-video looks (atlas_looks.js; the owner, 2026-11-30: "different styles/designs of the video as whole"): a look
  // swaps the palette, fonts, backdrop, card treatment and b-roll grade. "paper" is the approved Atlas look and its
  // values below are the literals the builders used before looks existed, so a paper render stays pixel-identical.
  const LK = (window.TFS_LOOK && window.TFS_LOOK(S.look || "paper", { W, H, V, U, px, SAFE })) || {};
  const C = Object.assign({ paper: "#EFE6D2", ink: "#1B2430", red: "#C8102E", teal: "#0F766E", yel: "#FCD116", muted: "#6b5a3f", sheet: "#F8F2E4",
    white: "#fff", onInk: "#fff", onYel: "#1B2430", docText: "#262019", backdrop: "rgba(239,230,210,.9)",
    stampBg: "rgba(248,242,228,.94)", chipBg: "rgba(248,242,228,.95)", land: "#E2D3B3", worldLine: "#C3AE86",
    landLine: "#9C8763", grid: "#C9B691", grat: "#B9A47C", sea0: "#F6EFDF", sea1: "#DCCCAA", empty: "#D6C9AA",
    xTint: "#F7D9DD", warnTint: "#FBEFC8", titleBg: "#1B2430", titleFg: "#fff" }, LK.C || {});
  const F = Object.assign({ disp: "Anton", sans: "Montserrat", serif: "Georgia,serif", ui: "'Segoe UI',sans-serif", cap: "Montserrat", k: 1, sk: 1 }, LK.F || {});   // sk: law-text size factor   // k: headline size factor
  const stage = document.getElementById("stage");
  const tl = gsap.timeline({ paused: true });
  const esc = (t) => String(t ?? "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

  function el(tag, style, html, parent) {
    const e = document.createElement(tag);
    if (style) e.setAttribute("style", style);
    if (html !== undefined) e.innerHTML = html;
    (parent || stage).appendChild(e);
    return e;
  }

  // ------------------------------------------------------------------ base: paper, grain, persistent atlas map
  stage.style.background = C.paper;
  if (SAFE) el("style", "",                         // detail inspection, 2026-11-30: no single word left alone on a line,
    ".ct,.sl,.bx div,.cd div,.dc div,.dp div,.ti div{text-wrap:pretty}.dp{box-sizing:border-box}" +
    ".bdg,.ltn,.ltr,.pnl div,.lt div,.ml,.cd div,.dp div span{text-wrap:balance}");          // short labels, dates and source lines balance   // law page in the safe width
  if (LK.css) el("style", "", LK.css);              // the look's card, b-roll and caption treatment (class selectors)
  if (LK.bg) LK.bg(el);                             // the look's own backdrop layers
  else {
    // v2: real paper texture with fold creases (textures/paper.jpg, made by make_textures.py), soft vignette on top
    el("div", `position:absolute;inset:0;background:url(textures/paper${V ? "_v" : ""}.jpg) center/cover`);
    el("div", "position:absolute;inset:0;background:radial-gradient(ellipse at 50% 40%,rgba(255,255,255,.18),rgba(120,90,50,.20))");
  }
  el("div", "position:absolute;width:0;height:0", `<svg width="0" height="0"><filter id="grain"><feTurbulence type="fractalNoise" baseFrequency=".85" numOctaves="2" seed="4" stitchTiles="stitch"/>` +
    `<feColorMatrix values="${LK.grain || "0 0 0 0 .35 0 0 0 0 .28 0 0 0 0 .18 0 0 0 .5 0"}"/></filter></svg>`);

  const G = S.geo;
  const v0 = G.views.ph;
  const mapWrap = el("div", "position:absolute;inset:0;opacity:0");
  mapWrap.innerHTML =
    `<svg id="atlas" width="${W}" height="${H}" viewBox="${v0.join(" ")}" preserveAspectRatio="xMidYMid meet">` +
    `<g stroke="${C.grid}" stroke-width="${G.grid.w}" stroke-dasharray="${G.grid.dash}" fill="none">${G.grid.d}</g>` +
    `<path d="${G.world}" fill="${C.land}" stroke="${C.worldLine}" stroke-width="${G.stroke}"/>` +
    `<path id="phProv" d="${G.phProv}" fill="${C.red}" fill-opacity="0" stroke="#7a0b1d" stroke-opacity="0" stroke-width="${G.stroke * 0.8}"/>` +
    `<path id="phLine" d="${G.ph}" fill="none" stroke="${C.red}" stroke-width="${G.stroke * 3}" stroke-linejoin="round"/>` +
    `<path id="nzFill" d="${G.nz}" fill="${C.teal}" fill-opacity="0" stroke="${C.teal}" stroke-width="${G.stroke * 2}" stroke-opacity="0"/>` +
    `</svg>`;
  const grain = el("div", `position:absolute;inset:0;filter:url(#grain);opacity:${LK.grainOpacity ?? ".35"};pointer-events:none`);
  const phLine = mapWrap.querySelector("#phLine");
  const L = phLine.getTotalLength();
  phLine.setAttribute("stroke-dasharray", `${L} ${L}`);
  // an instant opener (the Short's first frame is its feed thumbnail) starts with the map already traced and filled
  const OPEN = (S.shots || []).find((s) => s.k === "map" && s.instant && s.t0 <= 0.001);
  phLine.setAttribute("stroke-dashoffset", OPEN ? "0" : `${L}`);
  if (OPEN && OPEN.fill === "ph") {
    const pv = mapWrap.querySelector("#phProv");
    pv.setAttribute("fill-opacity", "0.85");
    pv.setAttribute("stroke-opacity", "1");
  }
  mapWrap.style.opacity = OPEN ? "1" : "0";
  tl.set(mapWrap, { opacity: OPEN ? 1 : 0 }, 0);

  const layer = (backdrop) => { const n = el("div", "position:absolute;inset:0;opacity:0");
    if (backdrop) n.dataset.bd = "1";              // the paper backdrop is added after the shot's HTML is set
    return n; };
  function inOut(node, s, from) {
    // the opening shot is fully on screen at 0.0 s: the first frame is the Short's thumbnail in the feed
    if (s.instant) tl.set(node, { opacity: 1, y: 0, x: 0, scale: 1 }, s.t0);
    else if (LK.enter) LK.enter(tl, node, s, from);   // the look's own entrance grammar
    else tl.fromTo(node, Object.assign({ opacity: 0 }, from || { y: 30 * U }), { opacity: 1, y: 0, x: 0, scale: 1, duration: ENTER, ease: "power2.out" }, s.t0);
    gone(node, s, 0.25, Math.max(s.t0 + 0.4, s.t1 - 0.25));
  }
  // a layer that builds its own parts: on safe verticals it fades in over 0.2 s instead of appearing at once (2026-11-30
  // review: the hard cut into the closing cards popped); the approved v5 Short keeps its instant set
  // hand-over on safe verticals (2026-11-30 detail inspection, rounds 3 to 5): a dissolve left two cards' text on
  // screen at once, and dropping a covered layer later popped through the see-through backdrops. Now a short dip:
  // the outgoing layer is gone 0.08 s before the change and the incoming one fades in over 0.1 s, so two texts are
  // never on screen together; before a map shot the outgoing layer fades as before.
  const SHOTS = (S.shots || []).slice().sort((a, b) => a.t0 - b.t0);
  const nextK = (s) => { const n = SHOTS.find((x) => x !== s && x.t0 >= s.t1 - 0.01 && x.t1 - x.t0 > 0.01); return n ? n.k : null; };
  const ENTER = SAFE ? 0.1 : 0.35;
  const gone = (n, s, d, at) => {
    const nk = nextK(s);
    if (SAFE && nk && nk !== "map") tl.to(n, { opacity: 0, duration: 0.08, ease: "none" }, Math.max(s.t0 + 0.2, s.t1 - 0.08));
    else tl.to(n, { opacity: 0, duration: d }, at);
  };
  const show = (n, s) => { if (SAFE && !s.instant) tl.fromTo(n, { opacity: 0 }, { opacity: 1, duration: ENTER }, s.t0); else tl.set(n, { opacity: 1 }, s.t0); };
  // a hyphenated term ("IX-D") never splits across lines on safe verticals
  const nb = (t) => (SAFE ? esc(t).replace(/\b(Article|Art\.|Section|Sec\.|Republic Act|RA|No\.)\s+/g, "$1\u00a0")
    .replace(/(\S*\w-\w\S*)/g, '<span style="white-space:nowrap">$1</span>') : esc(t));
  const badge = (txt) => txt ? `<div class="bdg" style="display:inline-block;margin-top:${px(18)};font:700 ${px(V ? 24 : 27)} ${F.ui};letter-spacing:.5px;color:${C.muted};max-width:${Math.round(W * (SAFE ? 0.74 : V ? 0.84 : 0.62))}px;white-space:normal;line-height:1.3;` +
    `background:${C.sheet};border:${px(2)} solid ${C.muted};border-radius:${px(8)};padding:${px(6)} ${px(12)}">SOURCE: ${nb(txt)}</div>` : "";
  const centerBox = `position:absolute;left:${SAFE ? 46 : 50}%;top:${SAFE ? "40%" : V ? "34%" : "47%"};transform:translate(-50%,-50%);width:${SAFE ? 78 : V ? 88 : 72}%;text-align:center`;

  // ------------------------------------------------------------------ shot builders
  const build = {
    map(s) {
      if (s.instant) tl.set(mapWrap, { opacity: 1 }, s.t0); else tl.to(mapWrap, { opacity: 1, duration: 0.4 }, s.t0);
      if (s.view) tl.to("#atlas", { attr: { viewBox: G.views[s.view].join(" ") }, duration: s.move || 1.6, ease: "power2.inOut" }, s.t0);
      if (s.draw && s.instant) tl.set(phLine, { attr: { "stroke-dashoffset": 0 } }, s.t0);
      else if (s.draw) tl.to(phLine, { attr: { "stroke-dashoffset": 0 }, duration: s.draw, ease: "power1.inOut" }, s.t0);
      if (s.fill === "ph" && s.instant) tl.set("#phProv", { attr: { "fill-opacity": 0.85, "stroke-opacity": 1 } }, s.t0);
      else if (s.fill === "ph") tl.to("#phProv", { attr: { "fill-opacity": 0.85, "stroke-opacity": 1 }, duration: 0.6 }, s.t0 + 0.3);
      if (s.fill === "nz") tl.to("#nzFill", { attr: { "fill-opacity": 0.85, "stroke-opacity": 1 }, duration: 0.6 }, s.t0 + 0.6);
      if (s.label) {
        const n = layer();
        n.innerHTML = `<div class="ml" style="position:absolute;${s.labelPos || `left:6%;top:${V ? 60 : 70}%`};${SAFE ? "max-width:74%;" : ""}font:800 ${px(V ? 40 : 34)} ${F.sans};color:${C.onYel};background:${C.yel};` +
          `padding:${px(10)} ${px(18)};border-radius:${px(8)};box-shadow:${px(5)} ${px(5)} 0 ${C.ink}">${esc(s.label)}</div>`;
        inOut(n, Object.assign({}, s, { t0: s.t0 + (s.labelDelay || 0) }), { x: -40 * U });
      }
      if (s.hide) tl.to(mapWrap, { opacity: 0, duration: 0.4 }, s.t1 - 0.4);
    },
    bigtext(s) {
      const n = layer();
      n.innerHTML = `<div style="${centerBox}"><div class="bx" style="display:inline-block;background:${C.sheet};border:${px(4)} solid ${C.ink};border-radius:${px(18)};box-shadow:${px(8)} ${px(8)} 0 ${C.ink};padding:${px(26)} ${px(40)}">` +
        `<div style="font:400 ${px((V ? 96 : 72) * F.k)}/1.05 ${F.disp};color:${C.ink};letter-spacing:1px">${esc(s.text)}</div>` +
        (s.sub ? `<div style="font:800 ${px(28)} ${F.sans};color:${C.red};margin-top:${px(14)};letter-spacing:2px">${esc(s.sub)}</div>` : "") + `</div>` +
        (s.src ? `<div>${badge(s.src)}</div>` : "") + `</div>`;
      inOut(n, s, { scale: 0.92 });
    },
    title(s) {
      const n = layer();
      if (s.mat) {                                     // v2 chapter card: numbered paper card on a cutting mat
        n.innerHTML = `<div style="position:absolute;inset:0;background:url(textures/mat${V ? "_v" : ""}.jpg) center/cover"></div>` +
          `<div class="card" style="position:absolute;left:50%;top:${V ? 40 : 50}%;width:${V ? 86 : 68}%;transform:translate(-50%,-50%) rotate(-2.5deg);` +
          `background:url(textures/paper.jpg) center/cover;box-shadow:0 ${px(22)} ${px(40)} rgba(0,0,0,.45);padding:${px(46)} ${px(56)};text-align:left;` +
          `display:flex;align-items:flex-start;gap:${px(44)}"><div style="flex:1;min-width:0">` +   // number gets its own column: it can never sit on the title
          (s.kicker ? `<div style="font:800 ${px(26)} ${F.sans};letter-spacing:6px;color:${C.red}">${esc(s.kicker)}</div>` : "") +
          `<div style="font:400 ${px((V ? 96 : 88) * F.k)}/1.02 ${F.disp};color:${C.ink};margin-top:${px(10)}">${s.html || esc(s.text)}</div></div>` +
          (s.num ? `<div class="cnum" style="flex:none;font:400 ${px((120) * F.k)}/0.9 ${F.disp};color:${C.red};opacity:.9;margin-top:${px(-6)}">${esc(s.num)}</div>` : "") + `</div>`;
        inOut(n, s, { y: 80 * U });
        tl.fromTo(n.querySelector(".card"), { rotation: -7 }, { rotation: -2.5, duration: 0.6, ease: "back.out(1.4)" }, s.t0);
        return;
      }
      n.innerHTML = `<div class="tt" style="position:absolute;inset:0;background:${C.titleBg}"></div><div style="${centerBox};color:${C.titleFg}">` +
        (s.kicker ? `<div style="font:800 ${px(26)} ${F.sans};letter-spacing:6px;color:${C.yel}">${esc(s.kicker)}</div>` : "") +
        `<div style="font:400 ${px((V ? 104 : 96) * F.k)}/1.02 ${F.disp};margin-top:${px(14)}">${s.html || esc(s.text)}</div></div>`;
      inOut(n, s, { scale: 1.06 });
    },
    broll(s) {                                         // v2: real photo (slow push) or video clip, graded, word and credit on top
      const n = layer();
      const media = s.kind === "video" ? `<div class="vslot"></div>`
        : `<img class="bi" src="${s.src}" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:${s.focus || "50% 50%"}">`;
      const gate = s.gate ? `<div style="position:absolute;inset:0;box-shadow:inset 0 0 0 ${px(26)} #0b0b0b, inset 0 0 ${px(90)} ${px(40)} rgba(0,0,0,.75);border-radius:${px(18)}"></div>` +
        `<div style="position:absolute;inset:0;filter:url(#grain);opacity:.55"></div>` : "";
      const longWord = SAFE && String(s.word || "").length > 18;       // a library label ("SUPREME COURT BUILDING, BAGUIO (FILE)")
      const word = s.word ? `<div class="bw" style="${SAFE ? "position:relative;text-wrap:balance;" : `position:absolute;left:${V ? 7 : 5}%;top:${V ? 52 : 62}%;`}font:400 ${px((V ? (longWord ? 46 : 64) : 76) * F.k)}/${longWord ? 1.12 : 1} ${F.disp};color:${C.paper};letter-spacing:1px;` +
        `background:rgba(140,20,25,.82);padding:${px(10)} ${px(22)};border-radius:${px(10)};box-shadow:${px(6)} ${px(6)} 0 rgba(15,20,32,.8)">${esc(s.word)}</div>` : "";
      const credit = s.credit ? `<div class="bc" style="${SAFE ? "position:relative;" : `position:absolute;right:${px(22)};top:${px(20)};`}font:700 ${px(V ? 20 : 19)} ${F.ui};color:#fff;` +
        `background:rgba(15,20,32,.7);padding:${px(5)} ${px(12)};border-radius:${px(6)}">${esc(s.credit)}</div>` : "";
      n.className = "brl";
      n.innerHTML = `<div style="position:absolute;inset:0;background:#111"></div>${media}${gate}${LK.brollOver || ""}` +
        (SAFE && (word || credit) ? `<div style="position:absolute;left:6%;bottom:33%;width:74%;display:flex;flex-direction:column;align-items:flex-start;gap:${px(22)}">${word}${credit}</div>` : word + credit);
      if (s.vid) {                                     // move the static video into this layer, under the gate, word and credit
        const v = document.getElementById(s.vid);
        if (v) n.querySelector(".vslot").replaceWith(v);
      }
      if (s.instant) tl.set(n, { opacity: 1 }, s.t0); else tl.fromTo(n, { opacity: 0 }, { opacity: 1, duration: SAFE ? 0.12 : 0.25 }, s.t0);
      gone(n, s, 0.2, Math.max(s.t0 + 0.3, s.t1 - 0.2));
      const img = n.querySelector(".bi");
      if (img) tl.fromTo(img, { scale: 1.0, xPercent: 0 }, { scale: 1.12, xPercent: s.pan || -2, duration: s.t1 - s.t0, ease: "none" }, s.t0);
      const w = n.querySelector(".bw");
      if (w) tl.fromTo(w, { opacity: 0, x: -40 * U }, { opacity: 1, x: 0, duration: 0.3, ease: "power2.out" }, s.t0 + 0.3);
    },
    doc(s) {
      const n = layer();
      let body = esc(s.body);
      (s.hl || []).forEach((h, i) => { body = body.replace(esc(h), `<span class="hl hl${i}" style="background-size:0% 100%">${esc(h)}</span>`); });
      const long = s.body.length > 260;                  // long quotes get smaller type so the card clears the captions
      const vlong = V && s.body.length > 380;            // very long: smaller again and lower, clear of the handle
      // safe verticals: the page hangs from 18% (below the handle) instead of centring, so a tall quote can never
      // rise under the handle (impeachment round 4: THE 1987 CONSTITUTION was hidden twice)
      n.innerHTML = `<div class="dp" style="position:absolute;left:${SAFE ? 46 : 50}%;top:${SAFE ? 18 : V ? (vlong ? 38 : 34) : (long ? 44 : 48)}%;width:${SAFE ? 72 : V ? 86 : (long ? 62 : 56)}%;transform:translate(-50%,${SAFE ? "0" : "-50%"}) rotate(-1.5deg);background:${C.sheet};` +
        `box-shadow:0 ${px(18)} ${px(40)} rgba(60,40,20,.35);padding:${px(54)} ${px(60)}">` +
        `<div style="font:700 ${px(18)} ${F.ui};letter-spacing:4px;color:${C.muted};text-align:center">${esc(s.head)}</div>` +
        `<div style="text-align:center;margin:${px(12)} 0 ${px(26)}"><span style="position:relative;display:inline-block;font:800 ${px(30)} ${F.sans};color:${C.red};letter-spacing:3px;padding:${px(6)} ${px(18)}">${nb(s.sec)}` +
        `<svg class="ring" viewBox="0 0 100 40" preserveAspectRatio="none" style="position:absolute;left:-6%;top:-30%;width:112%;height:160%;overflow:visible">` +
        `<path d="M 8 22 C 6 6, 70 2, 92 12 C 102 20, 88 36, 50 37 C 18 38, 2 30, 10 14" fill="none" stroke="${C.red}" stroke-width="${px(3.5)}" stroke-linecap="round" vector-effect="non-scaling-stroke" pathLength="100" stroke-dasharray="100" stroke-dashoffset="100"/></svg></span></div>` +
        `<div class="db" style="font:400 ${px((V ? (vlong ? 25 : long ? 30 : 36) : (long ? 25 : 32)) * F.sk)}/1.5 ${F.serif};color:${C.docText}">${body}</div>${badge(s.src)}</div>`;
      n.querySelectorAll(".hl").forEach((h) => h.setAttribute("style", `background-image:linear-gradient(${C.yel},${C.yel});background-repeat:no-repeat;background-position:0 70%;background-size:0% 70%;padding:0 ${px(3)}` +
        (SAFE && h.textContent.length <= 28 ? ";white-space:nowrap" : "")));   // a short highlight never splits (2026-11-30)
      inOut(n, s, { y: 60 * U, rotation: -4 });
      tl.to(n.querySelector(".ring path"), { attr: { "stroke-dashoffset": 0 }, duration: 0.6, ease: "power1.inOut" }, s.t0 + 0.35);   // hand-drawn circle
      (s.hl || []).forEach((h, i) => tl.to(n.querySelectorAll(".hl")[i], { backgroundSize: "100% 70%", duration: 0.7, ease: "power1.inOut" },
        s.t0 + 0.5 + i * Math.max(0.8, (s.t1 - s.t0 - 1.2) / Math.max(1, s.hl.length))));
    },
    cards(s) {
      const n = layer(true);
      const items = s.items.map((it, i) => `<div class="cd cd${i}" style="background:${C.sheet};border:${px(4)} solid ${C.ink};border-radius:${px(18)};box-shadow:${px(8)} ${px(8)} 0 ${C.ink};` +
        `padding:${px(22)} ${px(30)};${V ? "" : "flex:1"}"><div style="font:400 ${px((V ? 78 : 70) * F.k)}/1 ${F.disp};color:${it.color === "teal" ? C.teal : it.color === "ink" ? C.ink : C.red}">${esc(it.big)}</div>` +
        `<div style="font:800 ${px(V ? 30 : 26)}/1.25 ${F.sans};color:${C.ink};margin-top:${px(10)}">${esc(it.small)}</div></div>`).join("");
      // safe verticals: the source box flows right under the cards, clear of the stamp band (round 3: a stamp at 67%
      // covered a source box fixed at 60%)
      n.innerHTML = SAFE
        ? `<div style="position:absolute;left:6%;right:14%;top:20%;display:flex;flex-direction:column;gap:${px(28)}">${items}<div>${badge(s.src)}</div></div>`
        : `<div style="position:absolute;left:6%;right:${RIGHT(6)}%;top:${V ? 22 : 30}%;display:flex;flex-direction:${V ? "column" : "row"};gap:${px(28)}">${items}</div>` +
          `<div style="position:absolute;left:6%;top:${V ? 60 : 70}%">${badge(s.src)}</div>`;
      show(n, s);
      s.items.forEach((_, i) => tl.fromTo(n.querySelectorAll(".cd")[i], { opacity: 0, y: 50 * U }, { opacity: 1, y: 0, duration: 0.35, ease: "back.out(1.6)" },
        s.t0 + i * Math.max(0.5, (s.t1 - s.t0 - 1) / s.items.length)));
      gone(n, s, 0.25, s.t1 - 0.25);
    },
    bars(s) {
      const n = layer(true);
      // the value sits on the label line, never inside the bar (dry run: long values overflowed the fill)
      const rows = s.items.map((it, i) => `<div style="margin-bottom:${px(34)}"><div style="display:flex;justify-content:space-between;align-items:baseline;gap:${px(20)};margin-bottom:${px(10)}">` +
        `<div style="font:800 ${px(30)} ${F.sans};color:${C.ink}">${esc(it.label)}</div>` +
        `<div style="font:400 ${px((V ? 44 : 40) * F.k)} ${F.disp};color:${it.color === "teal" ? C.teal : C.red};white-space:nowrap">${esc(it.value)}</div></div>` +
        `<div class="tr" style="position:relative;height:${px(46)};background:${C.white};border:${px(3)} solid ${C.ink};border-radius:${px(10)};overflow:hidden">` +
        `<div class="bf bf${i}" style="position:absolute;left:0;top:0;bottom:0;width:0;background:${it.color === "teal" ? C.teal : C.red}"></div></div></div>`).join("");
      n.innerHTML = `<div style="position:absolute;left:${SAFE ? 6 : 8}%;right:${RIGHT(8)}%;top:${V ? 24 : 26}%">${rows}${badge(s.src)}</div>`;
      inOut(n, s);
      s.items.forEach((it, i) => tl.to(n.querySelectorAll(".bf")[i], { width: `${it.frac * 100}%`, duration: 0.9, ease: "power2.out" },
        s.t0 + 0.4 + i * Math.max(0.6, (s.t1 - s.t0 - 1.2) / s.items.length)));
    },
    timeline(s) {
      const n = layer(true);
      const it = s.items.map((x, i) => `<div class="ti ti${i}" style="display:flex;gap:${px(24)};align-items:flex-start;margin-bottom:${px(26)}">` +
        `<div class="td" style="flex:none;font:400 ${px((34) * F.k)} ${F.disp};color:${C.onInk};background:${C.ink};padding:${px(6)} ${px(14)};border-radius:${px(6)}">${esc(x.date)}</div>` +
        `<div style="font:800 ${px(30)}/1.25 ${F.sans};color:${C.ink};padding-top:${px(4)}">${esc(x.text)}</div></div>`).join("");
      n.innerHTML = `<div style="position:absolute;left:${SAFE ? 6 : 8}%;right:${RIGHT(8)}%;top:${V ? 20 : 20}%"><div style="border-left:${px(6)} solid ${C.red};padding-left:${px(30)}">${it}</div>` +
        (s.foot ? `<div style="font:400 ${px((54) * F.k)}/1.1 ${F.disp};color:${C.red};margin-top:${px(20)}">${esc(s.foot).split("\n").join("<br>")}</div>` : "") + `${badge(s.src)}</div>`;
      show(n, s);
      s.items.forEach((_, i) => tl.fromTo(n.querySelectorAll(".ti")[i], { opacity: 0, x: -40 * U }, { opacity: 1, x: 0, duration: 0.35 },
        s.t0 + i * Math.max(0.6, (s.t1 - s.t0 - 1.5) / (s.items.length + (s.foot ? 1 : 0)))));
      gone(n, s, 0.25, s.t1 - 0.25);
    },
    compare(s) {
      const n = layer(true);
      const card = (c, col) => `<div class="bx" style="flex:1;background:${C.sheet};border:${px(4)} solid ${C.ink};border-radius:${px(20)};box-shadow:${px(8)} ${px(8)} 0 ${C.ink};padding:${px(26)} ${px(30)}">` +
        `<div style="font:800 ${px(24)} ${F.sans};letter-spacing:4px;color:${col}">${esc(c.name)}</div><div style="font:400 ${px((V ? 92 : 86) * F.k)}/1 ${F.disp};color:${col};margin:${px(8)} 0">${esc(c.big)}</div>` +
        `<div style="font:800 ${px(26)}/1.3 ${F.sans};color:${C.ink}">${esc(c.small)}</div></div>`;
      n.innerHTML = `<div style="position:absolute;left:6%;right:${RIGHT(6)}%;top:${V ? 20 : 26}%;display:flex;flex-direction:${V ? "column" : "row"};gap:${px(30)};align-items:stretch">` +
        `${card(s.ph, C.red)}<div style="align-self:center;font:400 ${px((54) * F.k)} ${F.disp};color:${C.ink}">VS</div>${card(s.nz, C.teal)}</div>` +
        `<div style="position:absolute;left:6%;top:${V ? 60 : 70}%">${badge(s.src)}</div>`;
      inOut(n, s, { scale: 0.95 });
    },
    seats(s) {
      const n = layer(true);
      const dots = (k, total, col) => Array.from({ length: total }, (_, i) => `<span style="display:inline-block;width:${px(V ? 26 : 22)};height:${px(V ? 26 : 22)};margin:${px(3)};border-radius:50%;` +
        `background:${i < k ? col : C.empty}"></span>`).join("");
      const rows = s.items.map((it, i) => `<div class="sr sr${i}" style="margin-bottom:${px(30)}"><div style="font:800 ${px(30)} ${F.sans};color:${C.ink};margin-bottom:${px(8)}">${esc(it.label)}</div>` +
        `<div style="width:${SAFE ? Math.round(W * 0.78) + "px" : px(V ? 900 : 1000)};line-height:0">${dots(it.value, it.of, it.color === "ink" ? C.ink : it.color === "teal" ? C.teal : C.red)}</div></div>`).join("");
      n.innerHTML = `<div style="position:absolute;left:7%;top:${V ? 20 : 18}%">${rows}${badge(s.src)}</div>`;
      show(n, s);
      s.items.forEach((_, i) => tl.fromTo(n.querySelectorAll(".sr")[i], { opacity: 0, y: 30 * U }, { opacity: 1, y: 0, duration: 0.4 },
        s.t0 + i * Math.max(0.8, (s.t1 - s.t0 - 1) / s.items.length)));
      gone(n, s, 0.25, s.t1 - 0.25);
    },
    split(s) {
      const n = layer();
      n.innerHTML = `<div style="position:absolute;left:0;top:0;bottom:0;width:50%;background:${C.red}"></div><div style="position:absolute;right:0;top:0;bottom:0;width:50%;background:${C.teal}"></div>` +
        `<div style="position:absolute;left:4%;top:${V ? 21 : 12}%;width:42%;color:#fff;font:400 ${px((V ? 60 : 64) * F.k)}/1.05 ${F.disp}">${esc(s.left)}</div>` +
        `<div style="position:absolute;left:54%;top:${V ? 21 : 12}%;width:42%;color:#fff;font:400 ${px((V ? 60 : 64) * F.k)}/1.05 ${F.disp}">${esc(s.right)}</div>` +
        (s.text ? `<div style="position:absolute;left:50%;top:${V ? 46 : 64}%;transform:translateX(-50%);background:${C.paper};padding:${px(16)} ${px(30)};border-radius:${px(12)};` +
          `font:400 ${px((V ? 70 : 72) * F.k)}/1.05 ${F.disp};color:${C.ink};${V ? `width:${SAFE ? 72 : 80}%;white-space:normal;text-align:center${SAFE ? ";margin-left:-4%" : ""}` : "white-space:nowrap"}">${esc(s.text)}</div>` : "") +
        (s.src ? `<div style="position:absolute;left:4%;top:${V ? 58 : 72}%">${badge(s.src)}</div>` : "");
      inOut(n, s, { scale: 1.04 });
    },
  };
  const X = window.TFS_BLOCKS ? window.TFS_BLOCKS({ W, H, V, U, C, F, LK, tl, el, esc, px, layer, inOut, badge, build, show, gone, globe: G.globe, SAFE, fullMedia: SAFE && !!S.fullMedia }) : null;
  window.__atlasErrors = [];
  for (const s of S.shots) {
    // one bad shot must never blank the whole video: the timeline is only registered at the end of this script, so
    // an uncaught error here left every frame as the bare map (impeachment dry run, 2026-11-26)
    try {
      (build[s.k] || (() => { throw new Error("unknown shot " + s.k); }))(s);
      if (X && s.stamp) X.stamp(s);
      if (X && s.tags) X.tags(s);
    } catch (e) {
      window.__atlasErrors.push(`${s.k} at ${s.t0}: ${e && e.message}`);
      console.error("atlas: shot skipped", s.k, s.t0, e);
      if (S.debug) el("div", `position:absolute;left:2%;top:${30 + 3 * window.__atlasErrors.length}%;z-index:99;font:700 28px monospace;color:red;background:${C.white}`,
        esc(window.__atlasErrors[window.__atlasErrors.length - 1]));
    }
  }
  document.querySelectorAll("[data-bd]").forEach((n) => n.insertAdjacentHTML("afterbegin", `<div style="position:absolute;inset:0;background:${C.backdrop}"></div>`));

  // ------------------------------------------------------------------ karaoke captions (word-timed)
  if (S.words && S.words.length) {
    // captions stay inside a 7% side margin and wrap rather than run off-frame; Shorts sit at 72%, above the UI
    const capBox = el("div", `position:absolute;left:7%;right:7%;top:${V ? 72 : 86}%;text-align:center;z-index:9`);
    let group = [];
    const groups = [];
    const MAXC = V ? 26 : 44;                       // characters per caption line, so a line never wraps
    S.words.forEach((w, i) => {
      const len = group.reduce((n, x) => n + x.w.length + 1, 0);
      if (group.length && len + w.w.length > MAXC) { groups.push(group); group = []; }
      group.push(w);
      if (w.brk || i === S.words.length - 1) {
        const prev = groups[groups.length - 1];        // a lone last word joins the line before it (safe verticals)
        if (SAFE && group.length === 1 && prev && !prev[prev.length - 1].brk &&
            prev.reduce((n, x) => n + x.w.length + 1, 0) + group[0].w.length <= MAXC + 8) prev.push(...group);
        else groups.push(group);
        group = [];
      }
    });
    groups.forEach((g, gi) => {
      // no box (owner, 2026-11-24): white letters with a thin dark outline and a soft shadow around the letters only
      const o = Math.max(2, Math.round((V ? 2.4 : 2.6) * U));               // outline thickness in px
      const ring = [[1, 0], [-1, 0], [0, 1], [0, -1], [0.7, 0.7], [-0.7, 0.7], [0.7, -0.7], [-0.7, -0.7]]
        .map(([dx, dy]) => `${(dx * o).toFixed(1)}px ${(dy * o).toFixed(1)}px 0 rgba(15,20,32,.92)`).join(",");
      const line = el("div", `position:absolute;left:0;right:0;margin:0 auto;width:fit-content;max-width:100%;white-space:nowrap;opacity:0;font:800 ${px(V ? 34 : 38)}/1.2 ${F.cap};color:#fff;` +
        `text-shadow:${ring},0 ${px(3)} ${px(10)} rgba(0,0,0,.45);padding:${px(4)} ${px(8)}`, "", capBox);
      line.innerHTML = g.map((w, j) => `<span class="w${j}"${w.key ? ` style="display:inline-block;padding:0 ${px(9)};border-radius:${px(8)}"` : ""}>${esc(w.w)}</span>`).join(" ");
      const end = gi + 1 < groups.length ? Math.min(groups[gi + 1][0].t0, g[g.length - 1].t1 + 0.6) : g[g.length - 1].t1 + 0.6;
      tl.set(line, { opacity: 1 }, g[0].t0);
      tl.set(line, { opacity: 0 }, end);
      g.forEach((w, j) => {
        const sp = line.querySelectorAll("span")[j];
        if (w.key) {                               // key word: a filled box in TFS red (gold for numbers) that stays up
          const num = /[0-9₱%]/.test(w.w);
          tl.set(sp, { backgroundColor: num ? C.yel : C.red, color: num ? C.onYel : "#fff", textShadow: "none" }, w.t0);
          tl.fromTo(sp, { scale: 1.18 }, { scale: 1, duration: 0.18, ease: "back.out(2)", immediateRender: false }, w.t0);
          return;
        }
        tl.set(sp, { color: C.yel }, w.t0);
        tl.set(sp, { color: "#fff" }, w.t1 + 0.02);
      });
    });
  }

  // slow camera drift so no shot ever holds still (TFS rule: no freeze over 2 s): everything already on the stage
  // moves into one camera layer that breathes 1.0 to 1.035 every 6 s
  const cam = document.createElement("div");
  cam.setAttribute("style", `position:absolute;inset:0;transform-origin:50% 45%`);
  while (stage.firstChild) cam.appendChild(stage.firstChild);
  stage.appendChild(cam);
  if (V) {                                         // Reels/Shorts/TikTok watermark: outside the camera so it never moves; top-left of
    const wm = document.createElement("div");      // the platform safe zone (y 360 to 1420, clear of the right-side buttons)
    const o = [[2, 0], [-2, 0], [0, 2], [0, -2], [1.4, 1.4], [-1.4, 1.4], [1.4, -1.4], [-1.4, -1.4]].map(([x, y]) => `${x}px ${y}px 0 rgba(15,20,32,.85)`).join(",");
    wm.setAttribute("style", `position:absolute;left:${0.06 * W}px;top:${0.125 * H}px;display:flex;align-items:center;gap:${0.012 * W}px;opacity:.9;pointer-events:none`);
    if (SAFE) Object.assign(wm.style, { background: "rgba(15,20,32,.55)", padding: `${0.006 * W}px ${0.016 * W}px ${0.006 * W}px ${0.006 * W}px`,
      borderRadius: `${0.04 * W}px` });   // a soft plate: the white handle read light on light over cream paper (2026-11-30)
    wm.innerHTML = `<img src="textures/tfs_logo.png" style="width:${0.058 * W}px;height:${0.058 * W}px;border-radius:50%;box-shadow:0 2px 8px rgba(0,0,0,.45)">` +
      `<div style="font:800 ${0.027 * W}px Montserrat;color:#fff;letter-spacing:.5px;text-shadow:${o},0 3px 8px rgba(0,0,0,.4)">@thefilipinostandard</div>`;
    stage.appendChild(wm);
  }
  for (let t = 0, k = 0; t < S.duration; t += 6, k++) {
    // safe verticals keep 2% overscan: at scale 1.0 the 6 px drift uncovered a bright sliver at the edge (detail
    // inspection, 2026-11-30); the approved v5 Short keeps its own camera
    tl.to(cam, { scale: k % 2 ? (SAFE ? 1.02 : 1.0) : 1.035, x: (k % 2 ? 1 : -1) * 6 * U, duration: Math.min(6, S.duration - t), ease: "sine.inOut" }, t);
  }
  if (X && X.ticks()) {                            // per-frame drawing (globe, count-ups) as a pure function of time, driven
    const clock = { v: 0, t(x) { if (x === undefined) return this.v; this.v = x; X.tick(x); } };   // by a setter tween:
    tl.fromTo(clock, { t: 0 }, { t: S.duration, duration: S.duration, ease: "none", lazy: false }, 0);  // seek-safe
  }
  tl.set({}, {}, S.duration);
  window.__timelines = window.__timelines || {};
  window.__timelines[S.id] = tl;
})();
