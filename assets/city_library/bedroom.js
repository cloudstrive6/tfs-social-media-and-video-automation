(k, o) => { const g = new k.T.Group(); const T = k.T; const wood = k.mat(k.C.wood, { roughness: .85 }); const dark = k.mat('#5d4228', { roughness: .9 }); const cream = k.mat(k.C.cream, { roughness: .92 }); const blue = k.mat('#9ec0dd', { roughness: .95 }); const navy = k.mat('#2c3b52', { roughness: .9 }); const brass = k.mat(k.C.brass, { metalness: .55, roughness: .35 }); const bx = -10; const bz = -6.2;
const lx = [-3.25, 3.25], lz = [-2.05, 1.95]; for (let i = 0; i < 2; i++) { for (let j = 0; j < 2; j++) { g.add(k.cyl(.3, .36, 1.1, dark, [bx + lx[i], .55, bz + lz[j]], undefined, 10)); } }
g.add(k.box(7.4, .9, 4.6, wood, [bx, 1.2, bz], undefined, .14));
g.add(k.box(7.05, .8, 4.3, cream, [bx, 1.95, bz], undefined, .18));
g.add(k.box(7.2, .62, 3.15, blue, [bx, 2.42, -5.45], undefined, .22));
g.add(k.box(7.24, .4, .8, cream, [bx, 2.52, -7.05], undefined, .16));
g.add(k.box(3.5, .78, 1.6, cream, [bx + .1, 2.52, -7.85], [.05, 0, 0], .3));
g.add(k.box(7.6, 2.5, .6, dark, [bx, 2.15, -8.78], undefined, .16));
g.add(k.box(7.6, .62, .52, wood, [bx, 10.58, -9.2], undefined, .1));
g.add(k.box(7.6, .74, .48, wood, [bx, 4.56, -9.17], undefined, .1));
g.add(k.box(.62, 5.5, .44, wood, [bx - 3.4, 7.6, -9.22], undefined, .1));
g.add(k.box(.62, 5.5, .44, wood, [bx + 3.4, 7.6, -9.22], undefined, .1));
g.add(k.box(8.5, .42, 1.15, wood, [bx, 4.12, -8.86], undefined, .12));
g.add(k.box(6.5, 5.3, .14, new T.MeshBasicMaterial({ color: '#c89155' }), [bx, 7.6, -9.46]));
g.add(k.box(6.6, 5.44, .16, k.mat('#aecbe0', { transparent: true, opacity: .26, roughness: .12, metalness: .2 }), [bx, 7.6, -9.08]));
g.add(k.box(.32, 5.4, .26, wood, [bx, 7.6, -8.97], undefined, .08));
g.add(k.box(6.5, .3, .22, wood, [bx, 7.44, -8.99], undefined, .08));
const n = 72, drops = new T.InstancedMesh(new T.BoxGeometry(.13, .95, .12), k.glow('#d6e6f4', .42), n), dum = new T.Object3D(), r = k.rng(31), dx = [], d0 = [], dv = [], dh = [];
for (let i = 0; i < n; i++) { dx.push(bx - 3.05 + r() * 6.1); d0.push(r()); dv.push(.55 + r() * .8); dh.push(.55 + r() * 1.2); }
drops.position.set(0, 0, -8.93);
const run = t => { for (let i = 0; i < n; i++) { const f = (d0[i] + t * dv[i] * .16) % 1; dum.position.set(dx[i], 10.1 - f * 5.3, 0); dum.scale.set(1, dh[i], 1); dum.updateMatrix(); drops.setMatrixAt(i, dum.matrix); } drops.instanceMatrix.needsUpdate = true; };
run(0); g.add(drops); g.idle = t => run(t);
g.add(k.box(2.4, 2.6, 2.1, wood, [-4.8, 1.4, -7.1], undefined, .14));
g.add(k.box(2.9, .38, 2.5, dark, [-4.8, 2.78, -7.12], undefined, .12));
g.add(k.box(2.0, .85, .16, cream, [-4.8, 1.85, -6.1], undefined, .1));
g.add(k.cyl(.26, .3, .5, brass, [-4.8, 1.86, -6.0], [1.5708, 0, 0], 12));
g.add(k.cyl(.95, 1.15, .36, brass, [-4.8, 3.05, -7.12], undefined, 16));
g.add(k.cyl(.24, .28, 1.5, brass, [-4.8, 3.9, -7.12], undefined, 12));
g.add(k.cyl(.82, 1.3, 1.4, k.glow('#f6cc86', .72), [-4.8, 5.25, -7.12], undefined, 18));
g.add(k.cyl(.5, .5, .3, k.glow('#ffe0a8', .8), [-4.8, 4.62, -7.12], undefined, 14));
const cx = 3.4, cz = -6.4, sx = [-1.2, 1.2], sz = [-1.15, 1.15];
for (let i = 0; i < 2; i++) { for (let j = 0; j < 2; j++) { g.add(k.cyl(.23, .26, 2.7, wood, [cx + sx[i], 1.35, cz + sz[j]], undefined, 10)); } }
g.add(k.box(3.1, .42, 2.9, wood, [cx, 2.62, cz], undefined, .12));
g.add(k.box(.34, 3.5, .34, wood, [cx - 1.25, 4.3, cz - 1.2], undefined, .1));
g.add(k.box(.34, 3.5, .34, wood, [cx + 1.25, 4.3, cz - 1.22], undefined, .1));
g.add(k.box(3.0, .52, .3, wood, [cx, 5.82, cz - 1.21], undefined, .1));
g.add(k.box(2.5, .72, .26, dark, [cx, 4.35, cz - 1.16], undefined, .1));
g.add(k.box(2.5, .55, 2.0, cream, [cx, 3.02, cz + .1], undefined, .16));
g.add(k.box(2.25, .45, 1.75, cream, [cx + .08, 3.42, cz + .05], [0, .07, 0], .18));
g.add(k.box(1.1, .2, .95, navy, [cx - .1, 3.72, cz + .12], [0, .12, 0], .07));
const gx = 8.8, gz = -5.3;
g.add(k.box(3.1, 3.5, 1.9, navy, [gx, 1.78, gz], undefined, .28));
g.add(k.box(3.15, 1.35, 2.0, k.mat('#1f2c3e', { roughness: .9 }), [gx, 3.2, gz + .04], [.06, 0, 0], .24));
g.add(k.box(2.3, 1.6, .55, k.mat('#44597a', { roughness: .9 }), [gx, 1.3, gz + .92], undefined, .2));
g.add(k.cyl(.17, .17, .7, brass, [gx, 1.9, gz + 1.14], [1.5708, 0, 0], 10));
g.add(k.box(.5, 2.7, .34, k.mat('#1f2c3e', { roughness: .9 }), [gx - .8, 2.0, gz - 1.02], [-.06, 0, 0], .14));
g.add(k.box(.5, 2.7, .34, k.mat('#1f2c3e', { roughness: .9 }), [gx + .8, 2.05, gz - 1.0], [-.06, 0, 0], .14));
g.add(k.box(1.0, .42, .44, brass, [gx, 3.75, gz - .3], undefined, .16));
return g; }