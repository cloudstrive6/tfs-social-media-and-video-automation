/* Mixed format runtime: draws the pages in window.SPEC and registers one paused GSAP timeline for HyperFrames.
 *
 * src/tfs/media/mixed decides every place and time; this file only draws and moves. All times are film times. A long
 * film is built as several pages ("spans") that share one clock, so any frame looks the same whichever span draws it.
 * Paper is always solid: it slides, drops, flips, unfolds, grows or tears. Nothing fades, and nothing moves without a
 * reason. No clock, no random numbers, no network. The timeline is registered only when every picture and font has
 * loaded, and never if one fails. */
(() => {
  const S = window.SPEC, FPS = 60, root = document.getElementById("stage");
  const px = (n) => `${n}px`;
  const el = (parent, cls, css = {}, tag = "div") => {
    const e = document.createElement(tag);
    e.className = cls;
    Object.assign(e.style, css);
    parent.appendChild(e);
    return e;
  };
  // HyperFrames makes the page a few px larger than the video, then crops it. Everything is placed in this box, which
  // is always exactly the size of the video. Paper may reach past it, so the edge that is cropped off is never empty.
  const stage = el(root, "film", { width: px(S.w), height: px(S.h) });
  const at = (p) => ({ left: px(p.x), top: px(p.y), width: px(p.w), height: px(p.h) });
  const svg = (parent, p, html) => {
    const d = el(parent, "svg", at(p));
    d.innerHTML = `<svg width="${p.w}" height="${p.h}">${html}</svg>`;
    return d;
  };

  /* ------------------------------------------------ one pure timeline
   * What an element looks like depends only on the time asked for. It never depends on the frames drawn before it,
   * their order, or a running animation, so a frame is the same forwards, backwards, on its own, or where two parts of
   * a capture join. Each change keeps its own start value, worked out once, when every change is known. Where two
   * changes to one property overlap, the one that started later wins. GSAP only supplies the easing curves here, and
   * the outer timeline that HyperFrames drives. */
  const NEUTRAL = { x: 0, y: 0, rotation: 0, scaleX: 1, scaleY: 1 }, SOON = 1e-6;
  const changes = new Map();                                  // element -> { property: { base, list } }
  let count = 0;
  const each = (e) => (e instanceof Element ? [e] : [...e]);
  const whole = ({ scale, ...v }) => (scale === undefined ? v : { ...v, scaleX: scale, scaleY: scale });
  const track = (e, k) => {
    if (!changes.has(e)) changes.set(e, {});
    const mine = changes.get(e);
    if (!mine[k]) {
      const start = k in NEUTRAL ? NEUTRAL[k] : k === "visibility" ? e.style.visibility || "inherit"
        : k === "strokeDashoffset" ? Number(e.style.strokeDashoffset || 0) : "";
      mine[k] = { base: start, list: [] };
    }
    return mine[k];
  };
  const add = (e, k, t, d, ease, a, b) => {
    if (!(d >= 0) || (d > 0 && typeof b !== "number")) throw new Error(`${k} cannot move over ${d} s to ${b}`);
    track(e, k).list.push({ t, d, ease: d ? gsap.parseEase(ease) : null, a, b, n: count++ });
  };
  const film = {
    base(e, vars) {                                           // what it is before anything changes it
      for (const [k, v] of Object.entries(whole(vars))) track(e, k).base = v;
    },
    set(e, vars, t) {
      for (const x of each(e)) for (const [k, v] of Object.entries(whole(vars))) add(x, k, t, 0, "", v, v);
      return film;
    },
    to(e, { duration, ease = "none", ...vars }, t) {          // from whatever it is at that moment
      for (const x of each(e)) for (const [k, v] of Object.entries(whole(vars))) add(x, k, t, duration, ease, undefined, v);
      return film;
    },
    from(e, start, { duration, ease = "none", ...end }, t) {
      const a = whole(start), b = whole(end);
      if (Object.keys(a).sort().join() !== Object.keys(b).sort().join()) throw new Error("a move needs both its ends");
      for (const x of each(e)) for (const k of Object.keys(b)) add(x, k, t, duration, ease, a[k], b[k]);
      return film;
    },
  };
  const valueOf = (c, t) => (!c.d || t >= c.t + c.d ? c.b : c.a + (c.b - c.a) * c.ease(Math.max(0, t - c.t) / c.d));
  const settleChanges = () => {
    for (const mine of changes.values()) for (const { base, list } of Object.values(mine)) {
      list.sort((a, b) => a.t - b.t || a.n - b.n);
      list.forEach((c, i) => { if (c.a === undefined) c.a = i ? valueOf(list[i - 1], c.t) : base; });
    }
  };
  const draw = (t) => {
    for (const [e, mine] of changes) {
      const now = {};
      for (const k in mine) {
        const { base, list } = mine[k];
        let last = null;
        for (const c of list) { if (c.t > t + SOON) break; last = c; }
        now[k] = last ? valueOf(last, t) : base;
      }
      const { x = 0, y = 0, rotation = 0, scaleX = 1, scaleY = 1, ...rest } = now;
      if (Object.keys(now).some((k) => k in NEUTRAL))
        e.style.transform = `translate(${x.toFixed(3)}px,${y.toFixed(3)}px) rotate(${rotation.toFixed(4)}deg) ` +
          `scale(${scaleX.toFixed(5)},${scaleY.toFixed(5)})`;
      for (const k in rest) e.style[k] = rest[k];
    }
  };
  // shown from `t`, in one step; the move itself starts off the page, edge-on or at no size, so nothing pops in
  const appear = (e, t) => { e.style.visibility = "hidden"; film.set(e, { visibility: "inherit" }, t); };
  const from = film.from;

  /* ------------------------------------------------ parts: what a node is made of */
  const part = {
    cut(d, p) {
      const c = el(d, p.hole ? "cut hole" : "cut", at(p));
      el(c, "shadow", { clipPath: p.outer }, "b");
      if (!p.hole) el(c, "rim", { clipPath: p.outer }, "b");
      el(c, "face", { clipPath: p.face, backgroundColor: p.c }, "b");
    },
    img(d, p, n) {
      const box = el(d, p.paper ? "pics sheet" : "pics", at(p));
      if (p.safe) el(d, "safe", { left: px(p.safe[0]), top: px(p.safe[1]), width: px(p.safe[2]), height: px(p.safe[3]) });
      const sets = p.files.map((names, m) => {
        const s = el(box, "set", { visibility: m ? "hidden" : "inherit" });
        // what this drawing says, for the timed list of words on screen: "?" when nobody knows
        s.dataset.words = p.words && p.words[m] ? p.words[m].join(" ") : "?";
        if (n.ch !== undefined) s.dataset.letter = n.letter;
        names.forEach((name, i) => {
          const im = el(s, names.length > 1 ? `boil b${i}` : "", {}, "img");
          im.src = `a/${name}`;
        });
        return s;
      });
      let now = 0;
      for (const [t, m, settle] of n.moods || []) {          // a new face on its word, with a small squash
        if (m !== now) film.set(sets[now], { visibility: "hidden" }, t).set(sets[m], { visibility: "inherit" }, t);
        from(box, { scaleX: 1 + n.squash, scaleY: 1 - n.squash }, { scaleX: 1, scaleY: 1, duration: settle,
          ease: "back.out(3)" }, t);
        now = m;
      }
      if (n.acts && !p.paper) act(box, n.acts);
    },
    face(d, p) { el(d, "facebox", at(p)); },
    ln(d, p, n) {
      const e = el(d, "ln", { left: px(p.x), top: px(p.y), width: px(p.w), height: px(p.h), textAlign: p.a,
        font: `${p.f === "Anton" ? 400 : p.f === "Montserrat" ? 800 : 700} ${p.s}px/${p.lh}px "${p.f}"`, color: p.c });
      e.dataset.whole = p.whole;
      e.dataset.of = p.of;
      const line = el(e, "", {}, "span");
      let done = 0;
      for (const [a, b, i] of p.hl || []) {                   // a highlight lives inside its own words, so it always
        line.append(p.text.slice(done, a));                   // has their exact place, width and height
        const words = el(line, "marked", {}, "span"), bar = el(words, "hl", { background: n.tan }, "i");
        words.append(p.text.slice(a, b));
        const [t, dur] = n.hl[i];
        film.base(bar, { scaleX: 0 });
        from(bar, { scaleX: 0 }, { scaleX: 1, duration: dur, ease: "power1.inOut" }, t);
        done = b;
      }
      line.append(p.text.slice(done));
    },
    ink(d, p) {                                               // simple cut or drawn shapes with no words: floors, dots
      svg(d, p, p.shapes.map(([path, fill, w, colour]) => `<path d="${path}" fill="${fill || "none"}" ` +
        `stroke="${w ? colour || "#1F1C1A" : "none"}" stroke-width="${w}"/>`).join(""));
    },
    curl(d, p) { el(d, `curl ${p.side}`, at(p)); },
    rule(d, p) { el(d, "rule", at(p)); },
    tail(d, p) { svg(d, p, `<path d="${p.d}" transform="translate(4 8)" fill="rgba(38,24,10,.3)"/>` +
      `<path d="${p.d}" fill="#FBF5E6"/>`); },
    tick(d, p, n) {
      const art = { tick: ["#2B8A8A", "M14 54L40 80L90 16"], x: ["#C8202F", "M20 20L80 82M80 18L22 84"],
        warn: ["#E39A12", "M50 14L50 60M50 80L50 84"] }[p.m] || ["none", "M0 0"];
      const s = svg(d, p, `<g transform="scale(${p.w / 100})"><path class="box" d="M4 7L95 3L97 95L6 97Z"/>` +
        `<path class="pen" pathLength="100" stroke="${art[0]}" stroke-dashoffset="0" d="${art[1]}"/></g>`)
        .querySelector(".pen");
      if (!p.m) s.style.visibility = "hidden";               // an empty box
      else if (n.in) {                                       // hidden until it starts: a round pen tip is a dot even
        const t = n.in.t + n.in.settle * 0.35;               // when the line has no length
        appear(s, t);
        from(s, { strokeDashoffset: 100 }, { strokeDashoffset: 0, duration: n.in.settle * 0.6, ease: "power1.in" }, t);
      }
    },
    string(d, p, n) {
      const legs = p.pts.slice(1).map((b, i) => `M${p.pts[i].join(" ")}L${b.join(" ")}`);
      const paths = (cls, dy) => legs.map((q) => `<path class="${cls}" pathLength="100" transform="translate(0 ${dy})" ` +
        `stroke="${cls === "leg" ? p.c : ""}" d="${q}"/>`).join("");
      const pins = p.pts.map(([x, y]) => `<g transform="translate(${x} ${y})"><g class="pin"><circle r="15" cx="2" cy="4"` +
        ` fill="rgba(38,24,10,.35)"/><circle r="14" fill="${p.c}" stroke="#FBF6E9" stroke-width="4"/></g></g>`).join("");
      const s = svg(d, p, paths("legshadow", 5) + paths("leg", 0) + pins);
      const pick = (q) => [...s.querySelectorAll(q)];
      p.times.forEach((x, i) => {
        if (!x) return;                                      // this pin is there from the start
        const [t, lead, settle] = x;
        if (i) for (const q of [".leg", ".legshadow"]) {
          const e = pick(q)[i - 1];
          e.style.strokeDashoffset = 100;
          from(e, { strokeDashoffset: 100 }, { strokeDashoffset: 0, duration: lead, ease: "power2.in" }, t - lead);
          appear(e, t - lead);                               // a round line cap would show as a dot before it starts
        }
        const pin = pick(".pin")[i];
        appear(pin, t - 0.1);
        from(pin, { scale: 0 }, { scale: 1.25, duration: 0.1, ease: "power1.in" }, t - 0.1);
        film.to(pin, { scale: 1, duration: settle, ease: "back.out(3)" }, t);
      });
    },
    cells(d, p, n) {
      const [t, lead] = n.fill;
      const full = Math.ceil(p.fill - 1e-6);
      for (let i = 0; i < p.n; i++) {
        const c = el(d, "cell", { left: px(p.x + (i % p.cols) * p.cell), top: px(p.y + Math.floor(i / p.cols) * p.cell),
          width: px(p.cell), height: px(p.cell) });
        el(c, "", { background: p.off }, "b");
        if (i >= full) continue;
        const on = el(c, "", { background: p.c, clipPath: `inset(0 ${100 * (1 - Math.min(1, p.fill - i))}% 0 0)` }, "b");
        const d1 = Math.min(0.2, lead / 2), start = t - lead + (lead - d1) * (full > 1 ? i / (full - 1) : 1);
        appear(on, start);
        from(on, { scaleX: 0 }, { scaleX: 1, duration: d1, ease: "power2.out" }, start);
      }
    },
  };

  /* ------------------------------------------------ moves */
  const act = (e, { how, t, d }) => {
    const go = (v, k, ease, when) => film.to(e, { ...v, duration: d * k, ease }, when);
    if (how === "tilt") { go({ rotation: -1.5 }, 0.2, "power1.out", t - d * 0.2); go({ rotation: 6 }, 1, "back.out(2)", t); }
    if (how === "grow") { go({ scale: 0.97 }, 0.2, "power1.out", t - d * 0.2); go({ scale: 1.06 }, 1, "back.out(2.5)", t); }
    if (how === "sink") go({ y: 16, rotation: 3, scaleY: 0.96 }, 1, "power2.out", t);
    if (how === "jump") { go({ scaleY: 0.95 }, 0.2, "power1.out", t - d * 0.2);
      go({ y: -26, scaleY: 1.02 }, 0.4, "power2.out", t); go({ y: 0, scaleY: 1 }, 0.6, "bounce.out", t + d * 0.4); }
    if (how === "shake") [4, -3.4, 2.4, -1.4, 0].forEach((r, i) => go({ rotation: r }, 0.2, "sine.inOut", t + d * 0.2 * i));
  };

  // one short movement as the feeling changes, from the feet, then back to rest: `deg` is what moves a head 10 px
  const react = (e, [t, settle, how, deg]) => {
    const out = { back: { y: -8, rotation: -deg }, in: { scale: 1 + deg / 60 }, hop: { y: -10 }, up: { scaleY: 1 + deg / 60 },
      nod: { scaleY: 1 - deg / 60 }, shrink: { scale: 1 - deg / 60 }, sag: { scaleY: 1 - deg / 60 }, tilt: { rotation: deg },
      aside: { rotation: -deg } }[how];
    const home = Object.fromEntries(Object.keys(out).map((k) => [k, k.startsWith("scale") ? 1 : 0]));
    from(e, home, { ...out, duration: settle * 0.35, ease: "power2.out" }, t);
    film.to(e, { ...home, duration: settle * 0.65, ease: "power2.inOut" }, t + settle * 0.35);
  };

  function enter(d, n) {
    const { how, t, lead, settle, dx = 0, dy = 0 } = n.in, r = n.rot, r0 = r + (n.lean || 0);
    const a = t - lead;
    if (how === "slide") {                                   // thrown in: a little past its place, then it settles back
      const len = Math.hypot(dx, dy) || 1, ox = -dx / len * 12, oy = -dy / len * 12;
      from(d, { x: dx, y: dy, rotation: r0, scale: 1.05 }, { x: ox, y: oy, rotation: r - (r0 - r) * 0.12, scale: 1,
        duration: lead, ease: "power1.in" }, a);
      film.to(d, { scaleX: dx ? 0.97 : 1.02, scaleY: dx ? 1.02 : 0.97, duration: settle * 0.2, ease: "power1.out" }, t)
        .to(d, { x: 0, y: 0, rotation: r, scale: 1, duration: settle * 0.8, ease: "back.out(2)" }, t + settle * 0.2);
    } else if (how === "flip" || how === "unfold") {          // turned over from edge-on, or opened along its top fold
      const k = how === "flip" ? "scaleX" : "scaleY";
      d.style.transformOrigin = how === "flip" ? "50% 50%" : "50% 0";
      from(d, { [k]: 0, rotation: r0 }, { [k]: 1.04, rotation: r, duration: lead, ease: "power2.in" }, a);
      film.to(d, { [k]: 1, duration: settle, ease: "back.out(3)" }, t);
    } else if (how === "stand") {                             // a pop-up book figure stands up from its base
      d.style.transformOrigin = "50% 100%";
      from(d, { scaleY: 0, rotation: r }, { scaleY: 1.05, rotation: r, duration: lead, ease: "power2.in" }, a);
      film.to(d, { scaleY: 1, duration: settle, ease: "back.out(3)" }, t);
    } else if (how === "under") {                             // already there, under the cover that tears away
      from(d, { scale: 0.94 }, { scale: 1, duration: settle, ease: "back.out(2)" }, t);
    }
  }

  const grow = (d, inner, n) => {                             // a bar slides out from behind its own start line
    const { t, lead } = n.in, up = n.how === "up";
    // clipped on its start line only, so the bar keeps its rim and shadow on the other three sides
    d.style.clipPath = up ? "inset(-30px -30px 0 -30px)" : "inset(-30px -30px -30px 0)";
    from(inner, up ? { y: n.box[3] + 34 } : { x: -n.box[2] - 34 },
      { [up ? "y" : "x"]: 0, duration: lead, ease: "power2.out" }, t - lead);
  };

  const rip = (d, idle, n) => {                               // a whole cover trembles; on the word its halves fly off
    const { t, lead, dx, dy, turn } = n.in;
    if (n.half === undefined) {
      for (let i = 0; lead && i < 6; i++) film.to(d, { rotation: (i % 2 ? -0.7 : 0.7) * (i < 5), duration: lead / 6,
        ease: "sine.inOut" }, t - lead + i * lead / 6);
      return;
    }
    idle.style.clipPath = n.parts[0].outer;
    film.to(d, { x: dx, y: dy, rotation: turn, duration: n.off - n.on, ease: "power2.in" }, t);
  };

  const burst = (cam, n) => {                                 // ink lines shoot out from a key figure as it lands
    const [x, y, w, h] = n.box, pad = 70, t = n.in.t;
    let html = "";
    for (let i = 0; i < 14; i++) {
      const a = (i + 0.5) / 14 * Math.PI * 2, cx = w / 2 + pad, cy = h / 2 + pad, c = Math.cos(a), q = Math.sin(a);
      const k = Math.min((w / 2 + 12) / Math.max(1e-6, Math.abs(c)), (h / 2 + 12) / Math.max(1e-6, Math.abs(q)));
      const far = 30 + 22 * (i % 2);
      html += `<path class="ray" pathLength="100" d="M${cx + c * k} ${cy + q * k}L${cx + c * (k + far)} ${cy + q * (k + far)}"/>`;
    }
    const d = svg(cam, { x: x - pad, y: y - pad, w: w + 2 * pad, h: h + 2 * pad }, html);
    d.classList.add("burst");
    d.style.zIndex = n.z - 1;
    appear(d, t);
    film.set(d, { visibility: "hidden" }, t + 0.34);
    const rays = d.querySelectorAll(".ray");
    from(rays, { strokeDashoffset: 100 }, { strokeDashoffset: 0, duration: 0.12, ease: "power1.out" }, t);
    film.to(rays, { strokeDashoffset: -100, duration: 0.2, ease: "power2.in" }, t + 0.14);
  };

  const scraps = (cam, n) => {                                // cut-paper scraps fly behind the people, then fall
    const [x, y, w, h] = n.box;
    for (const s of n.scraps) {
      const e = el(cam, "scrap", { left: px(x + w / 2), top: px(y + h / 2), width: px(s.w), height: px(s.h),
        background: s.c });
      appear(e, n.in.t);
      from(e, { x: s.x * w * 0.4, rotation: 0 }, { x: s.x * S.w * 0.8, rotation: s.r, duration: 1.5, ease: "power1.out" },
        n.in.t);
      film.to(e, { y: -s.up * S.h, duration: 0.45, ease: "power2.out" }, n.in.t)
        .to(e, { y: S.h, duration: 1.05, ease: "power2.in" }, n.in.t + 0.45)
        .set(e, { visibility: "hidden" }, n.in.t + 1.5);
    }
  };

  /* ------------------------------------------------ pages */
  const live = [];                                            // what moves a little on every frame
  const build = (root, n) => {
    const [x, y, w, h] = n.box;
    const d = el(root, "n", { left: px(x), top: px(y), width: px(w), height: px(h), zIndex: n.z });
    d.dataset.id = n.id;
    d.dataset.role = n.role;
    if (n.item !== undefined) d.dataset.item = n.item;
    if (n.src) d.dataset.src = "1";
    const idle = el(d, "idle");
    n.parts.forEach((p) => {                                  // every element says which kind of part it belongs to
      const before = idle.children.length;
      part[p.t](idle, p, n);
      [...idle.children].slice(before).forEach((e) => { e.dataset.part = p.t; });
    });
    film.base(d, { rotation: n.rot });
    if (n.role === "cover" && n.in) rip(d, idle, n);
    else if (n.role === "bar" && n.in) grow(d, idle, n);
    else if (n.in) enter(d, n);
    // Python decides when each piece is on screen, and its list of words and drawings uses the same times
    if (n.on !== undefined && n.on !== null) appear(d, n.on);
    if (n.off !== undefined && n.off !== null) {
      if (n.src) film.to(d, { scaleX: 0, duration: S.leave, ease: "power2.in" }, n.off - S.leave);      // it turns over
      film.set(d, { visibility: "hidden" }, n.off);
    }
    for (const r of n.reacts || []) react(idle, r);
    return [d, idle];
  };

  for (const p of S.pages) {
    const page = el(stage, "page"), cam = el(page, "cam");
    page.dataset.key = p.key;
    page.dataset.scene = p.scene;
    for (const n of p.nodes) {
      const [d, idle] = build(cam, n);
      if (n.role === "person") idle.style.transformOrigin = "50% 100%";
      if (n.burst) burst(cam, n);
      if (n.scraps) scraps(cam, n);
      if (n.wave) {                                           // things rock back as the sheet drags over them
        film.set(d, { y: -16, rotation: n.rot + n.wave[1] }, p.t0);       // already pulled up when the page appears
        film.to(d, { y: 0, rotation: n.rot, duration: 0.4, ease: "back.out(2.2)" }, n.wave[0]);
      }
    }
    // the first page is there from frame 0, which is the feed thumbnail
    if (p.show[0] > 0) appear(page, p.show[0]);
    if (p.show[1] < S.total) film.set(page, { visibility: "hidden" }, p.show[1]);
    live.push({ p, cam, page });
  }

  /* ------------------------------------------------ page turns: covers that slide in and out, and reveals */
  const reveals = [];
  for (const u of S.turns) {
    const a = u.t - u.d / 2, b = u.t + u.d / 2;
    u.nodes.forEach((n, i) => {                               // in from one side, still for a moment, out the other way
      const [d] = build(stage, { ...n, in: null });
      d.classList.add("turn");
      d.dataset.turn = u.kind;
      const still = u.t - u.hold, leave = u.t + u.hold;
      appear(d, a);
      from(d, { x: n.come[0], y: n.come[1] }, { x: 0, y: 0, duration: still - a - n.late, ease: "power1.out" }, a + n.late);
      film.to(d, { x: n.go[0], y: n.go[1], duration: b - leave - n.late, ease: "power1.in" }, leave)
        .set(d, { visibility: "hidden" }, b);
      d.style.zIndex = 60 + i;
    });
    if (!u.reveal) continue;
    const now = live.find((x) => x.p.key === u.key), old = live.find((x) => x !== now && Math.abs(x.p.t1 - u.t) < 1e-6);
    if (!now || !old) continue;                               // this span ends or starts in the middle of nothing
    const rim = el(stage, "reveal rim"), flap = el(stage, "reveal flap");
    rim.style.visibility = flap.style.visibility = "hidden";
    reveals.push({ u, a, b, now, old, rim, flap });
  }
  /* -- shapes of a page turn: worked out from the saved turn, how far it has got and the frame's size, and nothing else */
  const fine = (v) => {
    if (!Number.isFinite(v) || Math.abs(v) > 1e6) throw new Error(`a page turn has a wrong number: ${v}`);
    return v;
  };
  // With fewer than 3 points, nothing is left to show. An empty polygon is not valid: the browser would ignore it, and
  // the whole page would show.
  const poly = (pts) => (pts.length < 3 ? "inset(50%)"
    : `polygon(${pts.map(([x, y]) => `${fine(x).toFixed(2)}px ${fine(y).toFixed(2)}px`).join(",")})`);
  // the part of a shape on one side of a straight line through (px, py): the side that (nx, ny) points to
  const side = (pts, px, py, nx, ny) => {
    const at = ([x, y]) => (x - px) * nx + (y - py) * ny, out = [];
    pts.forEach((p, i) => {
      const q = pts[(i + 1) % pts.length], u = at(p), v = at(q);
      if (u >= 0) out.push(p);
      if ((u >= 0) !== (v >= 0)) out.push([p[0] + (q[0] - p[0]) * u / (u - v), p[1] + (q[1] - p[1]) * u / (u - v)]);
    });
    return out;
  };
  // `page` is what still shows of the page that is cut, `rim` is its paper edge, `flap` is the back of a folded part,
  // and `move` is how far the page and its edge have moved
  const turnShapes = (u, progress, W, H) => {
    // checked first: comparing anything with NaN is false, so a wrong number could leave no points and hide a page
    [W, H, ...(u.at || []), ...(u.way || []), ...(u.corner || []), ...(u.edge || [])].forEach(fine);
    const x = Math.min(1, Math.max(0, fine(progress))), k = x * x * (3 - 2 * x);
    if (u.kind === "hole") {
      const [cx, cy] = u.at, far = 1.3 * Math.hypot(Math.max(cx, W - cx), Math.max(cy, H - cy));
      const ring = (more) => u.edge.map((q, i) => {
        const g = i / u.edge.length * 2 * Math.PI, d = k * far * q + (k > 0 ? more : 0);
        return [cx + Math.cos(g) * d, cy + Math.sin(g) * d];
      });
      return { page: poly(ring(0)), rim: poly(ring(16)), flap: "", move: null };
    }
    if (u.kind === "slide") {                                 // the next page slides over this one, torn edge first
      const [sx, sy] = u.way, dx = -sx * (1 - k) * (W + 40), dy = -sy * (1 - k) * (H + 40), n = u.edge.length - 1;
      const lead = (more) => u.edge.map((q, i) => {
        const over = 24 + q + more;
        return sx ? [sx > 0 ? W + over : -over, -40 + (H + 80) * i / n] : [-40 + (W + 80) * i / n, sy > 0 ? H + over : -over];
      });
      const tail = sx ? [[sx > 0 ? -40 : W + 40, H + 40], [sx > 0 ? -40 : W + 40, -40]]
        : [[W + 40, sy > 0 ? -40 : H + 40], [-40, sy > 0 ? -40 : H + 40]];
      return { page: poly([...lead(0), ...tail]), rim: poly([...lead(14), ...tail]), flap: "", move: [fine(dx), fine(dy)] };
    }
    if (u.kind !== "fold") throw new Error(`there is no reveal called ${u.kind}`);
    // a corner folds over and takes this page away with it
    const [right, bottom] = u.corner, cx = right * W, cy = bottom * H, len = Math.hypot(W, H);
    const nx = (right ? -1 : 1) * H / len, ny = (bottom ? -1 : 1) * W / len, q = k * 1.02 * 2 * W * H / len;
    const px = cx + nx * q, py = cy + ny * q, all = [[0, 0], [W, 0], [W, H], [0, H]];
    const back = side(all, px, py, -nx, -ny).map(([x1, y1]) => {
      const d = (x1 - px) * nx + (y1 - py) * ny;
      return [x1 - 2 * d * nx, y1 - 2 * d * ny];              // the back of the folded part, over what is still there
    });
    return { page: poly(side(all, px, py, nx, ny)), rim: "", flap: k > 0 ? poly(back) : "inset(50%)", move: null,
      angle: fine(Math.atan2(ny, nx) * 180 / Math.PI + 90) };
  };
  /* -- end of shapes */

  // the browser ignores a shape it does not accept, and then the whole page would show, so that is an error
  const cut = (e, shape) => {
    e.style.clipPath = shape;
    if (!e.style.clipPath) throw new Error(`the browser did not accept a page turn's shape: ${shape.slice(0, 80)}`);
  };
  // worked out again for every frame from its time alone, so a frame looks the same however it was reached
  function reveal(t) {
    // a page can be in two reveals in a row, so everything is cleared before any reveal is drawn
    for (const { page } of live) Object.assign(page.style, { clipPath: "", transform: "", zIndex: "" });
    for (const { rim, flap } of reveals) {
      Object.assign(rim.style, { visibility: "hidden", clipPath: "", transform: "" });
      Object.assign(flap.style, { visibility: "hidden", clipPath: "", backgroundColor: "" });
      flap.style.removeProperty("--turn");
    }
    for (const { u, a, b, now, old, rim, flap } of reveals) {
      if (!(t >= a - 1e-6 && t < b - 1e-6)) continue;
      const s = turnShapes(u, (t - a) / u.d, S.w, S.h);
      const top = u.kind === "fold" ? old : now, under = u.kind === "fold" ? now : old;
      top.page.style.zIndex = 3;
      under.page.style.zIndex = 1;
      cut(top.page, s.page);
      const move = s.move ? `translate(${s.move[0].toFixed(2)}px,${s.move[1].toFixed(2)}px)` : "none";
      if (s.rim) {
        top.page.style.transform = rim.style.transform = move;
        cut(rim, s.rim);
        rim.style.visibility = "inherit";
      }
      if (s.flap) {
        cut(flap, s.flap);
        Object.assign(flap.style, { visibility: "inherit", backgroundColor: u.back });
        flap.style.setProperty("--turn", `${s.angle.toFixed(2)}deg`);
      }
    }
  }

  /* ------------------------------------------------ captions: the Atlas captions, one line at a time */
  const caps = el(stage, "caps");
  for (const c of S.caps) {
    const line = el(caps, "cap");
    appear(line, c.a);
    film.set(line, { visibility: "hidden" }, c.b);
    c.words.forEach((w, i) => {
      if (i) line.appendChild(document.createTextNode(" "));
      const e = el(line, w.key ? "key" : "", {}, "span");
      e.textContent = w.w;
      if (w.key) {
        const num = /[0-9₱%]/.test(w.w);
        film.set(e, { backgroundColor: num ? "#FCD116" : "#C8102E", color: num ? "#1B2430" : "#fff", textShadow: "none" }, w.a);
      } else film.set(e, { color: "#FCD116" }, w.a).set(e, { color: "#fff" }, w.b);
    });
  }
  if (S.ledge) {                                              // always in front of the pages and turns, behind captions
    const g = el(stage, "ledge", { ...at(S.ledge), clipPath: S.ledge.outer });
    el(g, "face", { clipPath: S.ledge.face, backgroundColor: S.ledge.c }, "b");
  }
  if (S.mark) {                                               // the live watermark, placed and styled as in atlas.js
    const m = el(stage, "mark");
    const logo = el(m, "", {}, "img");
    logo.src = "tfs_logo.png";
    logo.dataset.words = "TFS";                               // the letters drawn in the channel's logo
    el(m, "").textContent = "@thefilipinostandard";
  }

  /* ------------------------------------------------ one clock: redrawn lines and a slow camera */
  const ease = (u) => { const x = Math.min(1, Math.max(0, u)); return x * x * (3 - 2 * x); };
  function tick(frame) {
    const t = frame / FPS;
    root.dataset.b = Math.floor(frame * 8 / FPS + 1e-6) % 3;
    reveal(t);
    for (const { p, cam } of live) {                          // hidden pages too, so nothing is left from another frame
      const u = p.still ? 0 : Math.max(0, t - p.t0);
      let x = S.w / 2, y = S.h * 0.45, s = 1 + S.push * ease(u / Math.max(3, p.t1 - p.t0)), dy = 0;
      for (const [ft, fx, fy] of p.focus) {                   // lean towards whatever just landed
        const k = p.still ? 0 : ease((t - ft + 0.2) / 0.9);
        x += (fx - x) * k;
        y += (fy - y) * k;
      }
      for (const [bt, amp] of p.still ? [] : p.bumps) {       // the page jumps a little when something heavy lands
        const v = t - bt;
        if (v >= 0 && v < 0.4) dy += amp * Math.exp(-9 * v) * Math.sin(38 * v);
      }
      dy = Math.max(-S.shake, Math.min(S.shake, dy));         // never past the spare edge of a full-frame place
      cam.style.transform = `translate(${(x * (1 - s)).toFixed(3)}px,${(y * (1 - s) + dy).toFixed(3)}px) scale(${s.toFixed(5)})`;
    }
  }

  // HyperFrames seeks span time. Each frame is drawn from its own whole number and nothing else
  const clock = { f: 0, frame(v) {
    if (!arguments.length) return this.f;
    this.f = v;
    const frame = Math.round(v);
    draw(frame / FPS);
    tick(frame);
  } };
  settleChanges();
  const show = gsap.timeline({ paused: true });
  show.fromTo(clock, { frame: S.frame0 }, { frame: S.frame0 + S.frames, duration: S.frames / FPS, ease: "none", lazy: false }, 0);

  const pics = [...new Set([...S.textures, ...[...document.querySelectorAll("#stage img")].map((i) => i.getAttribute("src"))])];
  window.MIXED = { ready: false, error: "" };
  // One picture at a time: Chrome refuses some decodes when a large page asks for all of them at once, and a 15-minute
  // film must never need every picture at full size together.
  const load = async () => {
    for (const src of pics) {
      const i = new Image();
      i.src = src;
      await i.decode().catch(() => { throw new Error(`picture did not load: ${src}`); });
    }
    for (const i of document.querySelectorAll("#stage img")) {
      if (!i.complete) await new Promise((done) => { i.onload = i.onerror = done; });
      if (!i.naturalWidth) throw new Error(`picture did not load: ${i.getAttribute("src")}`);
    }
    for (const f of S.fonts) {
      const got = await document.fonts.load(f).catch(() => []);
      if (!got.length) throw new Error(`font did not load: ${f}`);
    }
  };
  load().then(() => {
    // every frame of every reveal is drawn once, so a wrong shape stops the film here and never reaches a frame
    for (const { a, b } of reveals) for (let n = Math.floor(a * FPS); n <= Math.ceil(b * FPS); n++) reveal(n / FPS);
    clock.frame(S.frame0);
    window.__timelines = window.__timelines || {};
    window.__timelines[S.id] = show;
    window.MIXED.ready = true;
  }).catch((e) => {
    // No timeline is registered, so a strict render (--no-best-effort) fails instead of drawing blank frames. The
    // stage stays: HyperFrames takes a page without one as ready, and would draw it blank.
    window.MIXED.error = String((e && e.message) || e);
    console.error("mixed: " + window.MIXED.error);
  });
})();
