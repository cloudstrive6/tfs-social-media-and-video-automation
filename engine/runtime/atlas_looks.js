/* TFS whole-video looks (2026-11-30). The owner: "you need to use different styles as well and not just a templated one
 * that we have ... We need to have different styles/designs of the video as whole for TFS."
 *
 * window.TFS_LOOK(name, {W, H, V, U, px, SAFE}) returns what atlas.js and atlas_blocks.js need to draw one look:
 *   C          palette tokens (any left out keep the paper value in atlas.js)
 *   F          font stacks: disp (headlines and numbers), sans (body), serif (quoted law text), ui, mono, cap (captions)
 *   bg(el)     backdrop layers, added first
 *   css        a stylesheet for the shared classes (.pnl panels, .bx boxes, .cd cards, .dc date cards, .dp document page,
 *              .mf photo frame, .sl side rows, .cr checklist rows, .tr bar tracks, .ml map label, .brl b-roll layers)
 *   brollOver  HTML laid over every full-screen photo (grade, vignette)
 *   enter(tl, node, s, from)  the look's entrance; exits stay the shared 0.25 s fade
 *   grain, grainOpacity       the film grain colour matrix and strength
 * "paper" returns {} so the approved Atlas look renders exactly as before. Deterministic: no clocks, no randomness.
 *
 * Looks, from the visual team's style atlas (Z:/Bryce-Brain/skills/global/visual-team/references/style-atlas.md),
 * built flat in HTML so they render on CPU in the cloud:
 *   case       "Case File": cork pin wall (atlas 21), pinned index cards, typewriter text: audits, cases, accountability
 *   blueprint  "Blueprint" (atlas 05): drafting blue, grid, white line cards, dimension ticks: budgets, roads, how it works
 *   night      "Night Desk" (atlas 07 Neon Sign, 11 LED Wall): dark newsroom, glowing numbers: prices, scams, breaking
 *   film       "Documentary": photo-led, dark editorial type, slow dissolves: places, people, history, OFWs
 */
(function (root) {
  const LOOKS = {
    // paper: nothing changes for the approved v5 Short; safe verticals grade library photos toward the paper palette
    paper: ({ SAFE }) => (SAFE ? { css: ".brl .bi,.brl .mi{filter:sepia(.22) saturate(.82) contrast(1.04)}" +
      "#atlas{-webkit-mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.3) 70%);mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.3) 70%)}" } : {}),

    case: ({ U, px }) => ({
      C: { paper: "#5B3F26", ink: "#1E1A16", red: "#D9232F", teal: "#1F5F5B", yel: "#F2C230", muted: "#5E4A33",
           sheet: "#F5EFDF", white: "#FFFDF6", onInk: "#F5EFDF", onYel: "#1E1A16", docText: "#1E1A16",
           backdrop: "rgba(96,70,42,.86)", stampBg: "rgba(245,239,223,.92)", chipBg: "rgba(245,239,223,.94)",
           land: "#EADFC2", worldLine: "#B79E70", landLine: "#8E7550", grid: "rgba(255,236,200,.16)", grat: "#B79E70",
           sea0: "#F4ECD8", sea1: "#D9C9A3", empty: "#D8CBAA", xTint: "#F3D3D3", warnTint: "#F7E7B8",
           titleBg: "#1E1A16", titleFg: "#F5EFDF" },
      F: { disp: "Anton", sans: "Inter,Montserrat", serif: "'Courier Prime',Inter,monospace",
           ui: "'Courier Prime',Inter,monospace", mono: "'Courier Prime',Inter,monospace", cap: "Montserrat", k: 1, sk: 0.8 },
      bg(el) {
        // cork: two seeded noise layers (fine grain and darker blotches) over a warm brown, then a vignette
        el("div", "position:absolute;inset:0;background:#93704A");
        el("div", "position:absolute;inset:0", `<svg width="100%" height="100%" style="position:absolute;inset:0"><filter id="cork">` +
          `<feTurbulence type="fractalNoise" baseFrequency=".75" numOctaves="3" seed="11" stitchTiles="stitch"/>` +
          `<feColorMatrix values="0 0 0 0 .30 0 0 0 0 .19 0 0 0 0 .09 0 0 0 1.4 -.35"/></filter>` +
          `<filter id="corkb"><feTurbulence type="fractalNoise" baseFrequency=".018" numOctaves="2" seed="5"/>` +
          `<feColorMatrix values="0 0 0 0 .22 0 0 0 0 .13 0 0 0 0 .05 0 0 0 1.2 -.45"/></filter>` +
          `<rect width="100%" height="100%" filter="url(#corkb)"/><rect width="100%" height="100%" filter="url(#cork)"/></svg>`);
        el("div", "position:absolute;inset:0;background:radial-gradient(ellipse at 50% 42%,rgba(255,226,180,.16),rgba(20,10,0,.42))");
      },
      grain: "0 0 0 0 .20 0 0 0 0 .13 0 0 0 0 .06 0 0 0 .6 0", grainOpacity: ".28",
      css:
        // pinned index cards: soft real shadow, no ink outline, faint ruled lines, a red pushpin, a slight tilt
        `.pnl,.bx,.cd,.dc,.dp{border:none!important;border-radius:${px(3)}!important;box-shadow:0 ${px(14)} ${px(26)} rgba(0,0,0,.5),0 ${px(2)} ${px(4)} rgba(0,0,0,.35)!important;` +
        `background-image:linear-gradient(180deg,transparent ${px(52)},rgba(200,40,40,.35) ${px(52)},rgba(200,40,40,.35) ${px(54)},transparent ${px(54)}),` +
        `repeating-linear-gradient(180deg,transparent 0,transparent ${px(40)},rgba(70,110,160,.16) ${px(40)},rgba(70,110,160,.16) ${px(42)})!important}` +
        `.bx,.cd,.dc{position:relative}` +
        `.pnl::before,.bx::before,.cd::before,.dc::before,.dp::before{content:"";position:absolute;left:50%;top:${px(-13)};width:${px(30)};height:${px(30)};margin-left:${px(-15)};border-radius:50%;` +
        `background:radial-gradient(circle at 36% 32%,#ff8a80 0,#C3141F 46%,#6d0710 100%);box-shadow:0 ${px(5)} ${px(6)} rgba(0,0,0,.55);z-index:4}` +
        `.cd:nth-child(odd),.dc:nth-child(odd){rotate:-1.3deg}.cd:nth-child(even),.dc:nth-child(even){rotate:1.1deg}.bx{rotate:-1deg}.pnl{rotate:.6deg}` +
        `.mf{border:${px(14)} solid #FFFDF6!important;border-bottom-width:${px(46)}!important;border-radius:${px(2)}!important;box-shadow:0 ${px(16)} ${px(30)} rgba(0,0,0,.55)!important;rotate:-1.6deg}` +
        `.sl{box-shadow:0 ${px(8)} ${px(14)} rgba(0,0,0,.4)!important;border-top:none!important;border-right:none!important;border-bottom:none!important}` +
        `.ml{top:53%!important;background:#F7E36B!important;font-family:Mansalva,Anton!important;font-size:${px(42)}!important;line-height:1.12!important;max-width:70%!important;box-shadow:0 ${px(8)} ${px(14)} rgba(0,0,0,.45)!important;rotate:-2.5deg;border-radius:0!important}` +
        `.brl .bi,.brl .mi{filter:sepia(.38) contrast(1.08) saturate(.78) brightness(.96)}` + `#atlas{-webkit-mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.28) 70%,rgba(0,0,0,.28) 100%);mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.28) 70%,rgba(0,0,0,.28) 100%)}` + `.bx>div:first-child,.cd>div,.big,.bn{text-wrap:balance}` +
        `.bw{font-family:Mansalva,Anton!important;background:#F7E36B!important;color:#1E1A16!important;box-shadow:0 ${px(8)} ${px(14)} rgba(0,0,0,.5)!important;rotate:-2deg;border-radius:0!important}`,
      brollOver: `<div style="position:absolute;inset:0;background:radial-gradient(ellipse at 50% 45%,rgba(0,0,0,0) 55%,rgba(20,10,0,.55))"></div>` +
        `<div style="position:absolute;inset:0;filter:url(#grain);opacity:.4"></div>`,
      enter(tl, node, s) {
        tl.fromTo(node, { opacity: 0, y: -34 * U }, { opacity: 1, y: 0, x: 0, scale: 1, duration: 0.14, ease: "back.out(1.5)" }, s.t0);
      },
    }),

    blueprint: ({ U, px }) => ({
      C: { paper: "#0D3361", ink: "#EAF3FF", red: "#FF6B57", teal: "#5ED6E8", yel: "#FFC247", muted: "#A9C4E6",
           sheet: "rgba(11,44,86,.97)", white: "rgba(255,255,255,.07)", onInk: "#0D3361", onYel: "#0D3361",
           docText: "#EAF3FF", backdrop: "rgba(11,42,80,.95)", stampBg: "rgba(11,44,86,.92)", chipBg: "rgba(11,44,86,.92)",
           land: "rgba(234,243,255,.08)", worldLine: "rgba(234,243,255,.5)", landLine: "rgba(234,243,255,.7)",
           grid: "rgba(234,243,255,.18)", grat: "rgba(234,243,255,.28)", sea0: "#1B5292", sea1: "#0E3A6C",
           empty: "rgba(234,243,255,.14)", xTint: "rgba(255,107,87,.2)", warnTint: "rgba(255,194,71,.18)",
           titleBg: "#0D3361", titleFg: "#EAF3FF" },
      F: { disp: "Oswald,Anton", sans: "Inter,Montserrat", serif: "Inter,Montserrat", ui: "Inter",
           mono: "'Courier Prime',Inter,monospace", cap: "Montserrat", k: 0.86, sk: 0.92 },
      bg(el) {
        const g = (a, w, step) => `linear-gradient(rgba(234,243,255,${a}) ${w}px,transparent ${w}px) 0 0/${step}px ${step}px,` +
          `linear-gradient(90deg,rgba(234,243,255,${a}) ${w}px,transparent ${w}px) 0 0/${step}px ${step}px`;
        const s = Math.round(30 * U);
        el("div", `position:absolute;inset:0;background:${g(0.16, 2, s * 5)},${g(0.07, 1, s)},radial-gradient(ellipse at 50% 34%,#1C5597,#0A2A50 78%)`);
        el("div", "position:absolute;inset:0;background:radial-gradient(ellipse at 50% 45%,rgba(0,0,0,0) 60%,rgba(0,10,30,.45))");
      },
      grain: "0 0 0 0 .7 0 0 0 0 .8 0 0 0 0 1 0 0 0 .35 0", grainOpacity: ".18",
      css:
        // drafting cards: a thin white outline, no fill shadow, a dashed dimension frame around each panel
        `.pnl,.bx,.cd,.dc,.dp,.cr,.sl{border:${px(2)} solid rgba(234,243,255,.92)!important;border-radius:0!important;box-shadow:none!important}` +
        `.bx,.cd,.dc{position:relative}` +
        `.pnl::after,.bx::after,.cd::after,.dc::after,.dp::after{content:"";position:absolute;inset:${px(-8)};border:${px(1)} dashed rgba(234,243,255,.4);pointer-events:none}` +
        `.mf{border:${px(3)} solid rgba(234,243,255,.95)!important;border-radius:0!important;box-shadow:0 0 0 ${px(10)} rgba(13,51,97,.6),0 0 0 ${px(11)} rgba(234,243,255,.5)!important}` +
        `.tr{border-radius:0!important}.td{border-radius:0!important}` +
        `.ml{border-radius:0!important;box-shadow:none!important;border:${px(2)} solid #0D3361}` +
        `img[src*="tfs_logo"]{box-shadow:0 0 0 ${px(2.5)} rgba(255,255,255,.9),0 2px 8px rgba(0,0,0,.45)!important}` + `.hl{color:#0D3361}.brl .bi,.brl .mi{filter:grayscale(1) contrast(1) brightness(1.14)}` + `#atlas{-webkit-mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.28) 70%,rgba(0,0,0,.28) 100%);mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.28) 70%,rgba(0,0,0,.28) 100%)}` + `.bx>div:first-child,.cd>div,.big,.bn{text-wrap:balance}` +
        `.bw{border-radius:0!important;background:#FFC247!important;color:#0D3361!important;box-shadow:none!important}`,
      brollOver: `<div style="position:absolute;inset:0;background:#2F7BD6;mix-blend-mode:multiply;opacity:.5"></div>` +
        `<div style="position:absolute;inset:0;background:linear-gradient(rgba(234,243,255,.10) 1px,transparent 1px) 0 0/${Math.round(30 * U)}px ${Math.round(30 * U)}px,` +
        `linear-gradient(90deg,rgba(234,243,255,.10) 1px,transparent 1px) 0 0/${Math.round(30 * U)}px ${Math.round(30 * U)}px"></div>`,
      enter(tl, node, s) {
        tl.fromTo(node, { opacity: 0, clipPath: "inset(0% 100% 0% 0%)" },
          { opacity: 1, clipPath: "inset(0% 0% 0% 0%)", x: 0, y: 0, scale: 1, duration: 0.14, ease: "power2.out" }, s.t0);
      },
    }),

    night: ({ U, px }) => ({
      C: { paper: "#070B16", ink: "#EEF2F8", red: "#FF3B4E", teal: "#22E0C0", yel: "#FFD23F", muted: "#93A1BE",
           sheet: "rgba(15,23,43,.97)", white: "rgba(255,255,255,.06)", onInk: "#070B16", onYel: "#070B16",
           docText: "#E6EAF2", backdrop: "rgba(7,11,22,.9)", stampBg: "rgba(7,11,22,.9)", chipBg: "rgba(7,11,22,.9)",
           land: "#17213C", worldLine: "#2C3B62", landLine: "#3B4D7A", grid: "rgba(120,150,220,.14)",
           grat: "rgba(120,150,220,.24)", sea0: "#10193A", sea1: "#070B16", empty: "#1F2B4A",
           xTint: "rgba(255,59,78,.16)", warnTint: "rgba(255,210,63,.14)", titleBg: "#070B16", titleFg: "#EEF2F8" },
      F: { disp: "'Bebas Neue',Anton", sans: "Inter,Montserrat", serif: "Inter,Montserrat", ui: "Inter",
           mono: "'Courier Prime',Inter,monospace", cap: "Inter", k: 1.12 },
      bg(el) {
        const d = Math.round(22 * U);
        el("div", `position:absolute;inset:0;background:radial-gradient(circle,rgba(130,160,230,.13) ${(1.2 * U).toFixed(1)}px,transparent ${(1.7 * U).toFixed(1)}px) 0 0/${d}px ${d}px,` +
          "radial-gradient(ellipse at 50% 18%,#18264A,#070B16 68%)");
        el("div", "position:absolute;left:0;right:0;top:0;height:40%;background:radial-gradient(ellipse at 50% 0%,rgba(255,59,78,.16),rgba(255,59,78,0) 70%)");
      },
      grain: "0 0 0 0 .6 0 0 0 0 .7 0 0 0 0 1 0 0 0 .3 0", grainOpacity: ".16",
      css:
        // dark glass panels with a glowing red top edge; big numbers glow
        `.pnl,.bx,.cd,.dc,.dp{border:${px(2)} solid rgba(238,242,248,.16)!important;border-radius:${px(16)}!important;` +
        `box-shadow:0 0 0 ${px(1)} rgba(255,59,78,.35),0 0 ${px(30)} rgba(255,59,78,.22),0 ${px(20)} ${px(44)} rgba(0,0,0,.6)!important}` +
        `.bx,.cd,.dc{position:relative}` +
        `.pnl::before,.bx::before,.cd::before,.dc::before,.dp::before{content:"";position:absolute;left:${px(18)};right:${px(18)};top:${px(-2)};height:${px(4)};border-radius:${px(2)};` +
        `background:#FF3B4E;box-shadow:0 0 ${px(14)} #FF3B4E,0 0 ${px(30)} rgba(255,59,78,.6)}` +
        `.cr,.sl{border-color:rgba(238,242,248,.2)!important;box-shadow:none!important}` +
        `.mf{border:${px(2)} solid rgba(238,242,248,.3)!important;border-radius:${px(16)}!important;box-shadow:0 0 ${px(34)} rgba(255,59,78,.3),0 ${px(20)} ${px(44)} rgba(0,0,0,.6)!important}` +
        `.big,.bn,.wb,.bv{text-shadow:0 0 ${px(10)} currentColor}` + `.bx>div:first-child,.cd>div,.big,.bn{text-wrap:balance}` +
        `.ml{box-shadow:0 0 ${px(26)} rgba(255,210,63,.55)!important}` +
        `img[src*="tfs_logo"]{box-shadow:0 0 0 ${px(2.5)} rgba(255,255,255,.9),0 2px 8px rgba(0,0,0,.45)!important}` + `.hl{color:#070B16}.brl .bi,.brl .mi{filter:brightness(.8) contrast(1.12) saturate(.85)}` + `#atlas{-webkit-mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.28) 70%,rgba(0,0,0,.28) 100%);mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.28) 70%,rgba(0,0,0,.28) 100%)}` +
        `.bw{background:rgba(255,59,78,.9)!important;box-shadow:0 0 ${px(26)} rgba(255,59,78,.65)!important}`,
      brollOver: `<div style="position:absolute;inset:0;background:#2A3F7A;mix-blend-mode:color;opacity:.38"></div>` +
        `<div style="position:absolute;inset:0;background:linear-gradient(180deg,rgba(7,11,22,.45),rgba(7,11,22,0) 28%,rgba(7,11,22,0) 58%,rgba(7,11,22,.6))"></div>`,
      enter(tl, node, s) {
        tl.fromTo(node, { opacity: 0, scale: 1.035 }, { opacity: 1, scale: 1, x: 0, y: 0, duration: 0.1, ease: "power3.out" }, s.t0);
      },
    }),

    film: ({ U, px }) => ({
      C: { paper: "#0E0D0C", ink: "#F4EFE6", red: "#E4572E", teal: "#79B4B7", yel: "#F2C14E", muted: "#BDB3A1",
           sheet: "rgba(20,18,16,.97)", white: "rgba(255,255,255,.06)", onInk: "#0E0D0C", onYel: "#0E0D0C",
           docText: "#EDE6DA", backdrop: "rgba(14,13,12,.96)", stampBg: "rgba(14,13,12,.88)", chipBg: "rgba(14,13,12,.88)",
           land: "#2A2622", worldLine: "#4A433C", landLine: "#5C534A", grid: "rgba(244,239,230,.08)",
           grat: "rgba(244,239,230,.16)", sea0: "#1F1C19", sea1: "#0E0D0C", empty: "#2F2A25",
           xTint: "rgba(228,87,46,.18)", warnTint: "rgba(242,193,78,.16)", titleBg: "#0E0D0C", titleFg: "#F4EFE6" },
      F: { disp: "'Playfair Display',Georgia,serif", sans: "Inter,Montserrat", serif: "'Playfair Display',Georgia,serif",
           ui: "Inter", mono: "Inter,Montserrat", cap: "Inter", k: 0.8 },
      bg(el) {
        el("div", "position:absolute;inset:0;background:radial-gradient(ellipse at 50% 38%,#24201C,#0B0A09 75%)");
      },
      grain: "0 0 0 0 .55 0 0 0 0 .5 0 0 0 0 .44 0 0 0 .55 0", grainOpacity: ".3",
      css:
        // editorial: no boxes, a thin accent rule on top, deep soft shadow; quoted text in the serif
        `.pnl,.bx,.cd,.dc,.dp{border:none!important;border-top:${px(4)} solid #E4572E!important;border-radius:0!important;box-shadow:0 ${px(30)} ${px(60)} rgba(0,0,0,.55)!important}` +
        `.cr,.sl{border:none!important;border-left:${px(6)} solid rgba(244,239,230,.5)!important;border-radius:0!important;box-shadow:none!important}` +
        `.mf{border:none!important;border-radius:0!important;box-shadow:0 ${px(30)} ${px(60)} rgba(0,0,0,.6)!important}` +
        `.tr,.td,.ml{border-radius:0!important;box-shadow:none!important}` +
        `img[src*="tfs_logo"]{box-shadow:0 0 0 ${px(2.5)} rgba(255,255,255,.9),0 2px 8px rgba(0,0,0,.45)!important}` + `.bx{background:#F4EFE6!important}.bx>div{color:#16130F!important}.bx>div+div{color:#E4572E!important}` + `.hl{color:#0E0D0C}.brl .bi,.brl .mi{filter:contrast(1.08) saturate(1.05) sepia(.08)}` + `#atlas{-webkit-mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.28) 70%,rgba(0,0,0,.28) 100%);mask-image:linear-gradient(180deg,#000 52%,rgba(0,0,0,.28) 70%,rgba(0,0,0,.28) 100%)}` + `.bx>div:first-child,.cd>div,.big,.bn{text-wrap:balance}` + `.big,.bn,.wb,.bv,.stp,.cd>div:first-child,.dc>div:nth-child(2){font-family:Oswald,Anton!important}` +
        `.bw{font-family:'Playfair Display',Georgia,serif!important;background:rgba(14,13,12,.7)!important;color:#F4EFE6!important;` +
        `border-left:${px(6)} solid #E4572E;border-radius:0!important;box-shadow:none!important}`,
      brollOver: `<div style="position:absolute;inset:0;background:#8A5A2B;mix-blend-mode:color;opacity:.28"></div>` +
        `<div style="position:absolute;inset:0;background:radial-gradient(ellipse at 50% 45%,rgba(0,0,0,0) 58%,rgba(0,0,0,.5))"></div>` +
        `<div style="position:absolute;inset:0;filter:url(#grain);opacity:.35"></div>`,
      enter(tl, node, s) {
        tl.fromTo(node, { opacity: 0, scale: 1.015 }, { opacity: 1, scale: 1, x: 0, y: 0, duration: 0.12, ease: "power1.out" }, s.t0);
      },
    }),
  };

  root.TFS_LOOK = function (name, ctx) {
    const f = LOOKS[name] || LOOKS.paper;
    return f(ctx);
  };
  root.TFS_LOOK_NAMES = Object.keys(LOOKS);
})(typeof window !== "undefined" ? window : globalThis);
