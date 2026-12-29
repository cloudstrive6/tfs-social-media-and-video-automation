import * as T from 'three';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
export const C={ink:'#0b1220',navy:'#14233f',cream:'#efe6d2',stone:'#cfc4ae',amber:'#ffab3d',red:'#c8402f',green:'#2f9e6b',wood:'#4a2415',brass:'#b98a3a'};
export const clamp=(x,a=0,b=1)=>Math.min(b,Math.max(a,x)), ss=(a,b,t)=>{const x=clamp((t-a)/(b-a));return x*x*(3-2*x)}, lerp=(a,b,k)=>a+(b-a)*k;
export const pop=(a,t,d=.35)=>{const x=clamp((t-a)/d);return x<=0?0:x>=1?1:1+2.2*Math.pow(x-1,3)+1.2*Math.pow(x-1,2)};
export function rng(s){return()=>{s|=0;s=s+0x6D2B79F5|0;let t=Math.imul(s^s>>>15,1|s);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}
export const mat=(c,o={})=>new T.MeshStandardMaterial({color:c,roughness:.82,metalness:0,...o});
export const glow=(c,i=1.6)=>new T.MeshStandardMaterial({color:'#000',emissive:c,emissiveIntensity:i});
export function mesh(g,m,p=[0,0,0],r=[0,0,0]){const o=new T.Mesh(g,m);o.position.set(...p);o.rotation.set(...r);o.castShadow=o.receiveShadow=true;return o}
export const box=(w,h,d,m,p,r,rad=0)=>mesh(rad?new RoundedBoxGeometry(w,h,d,4,rad):new T.BoxGeometry(w,h,d),m,p,r);
export const cyl=(a,b,h,m,p,r,s=24)=>mesh(new T.CylinderGeometry(a,b,h,s),m,p,r);
export function canvasTex(w,h,f){const c=document.createElement('canvas');c.width=w;c.height=h;f(c.getContext('2d'),w,h);const t=new T.CanvasTexture(c);t.colorSpace=T.SRGBColorSpace;t.anisotropy=8;return t}
// a document sheet: head, title, optional quote lines, sign line
export function sheet({head,title,sub,lines=7,sign=true,signed=0,size=[7,9.6],body}){
  const t=canvasTex(1120,1536,(g,w,h)=>{g.fillStyle='#f4ecd9';g.fillRect(0,0,w,h);g.fillStyle='#22304c';g.textAlign='center';
    g.font='800 44px M';g.fillText(head,w/2,150);g.font=`800 ${title.length>12?104:150}px M`;g.fillText(title,w/2,310);
    if(sub){g.font='800 50px M';g.fillText(sub,w/2,390)}
    g.fillRect(110,440,w-220,6);
    if(body){g.textAlign='left';g.font='800 72px M';body.forEach((l,i)=>{g.fillStyle=l.hot?'#c8402f':'#22304c';g.fillText(l.t??l,110,570+i*112)})}
    else {g.fillStyle='#a79c86';for(let i=0;i<lines;i++)g.fillRect(110,510+i*78,(i%3==2?.62:.95)*(w-220),20)}
    if(sign){g.fillStyle='#22304c';g.fillRect(110,1330,560,7);g.font='800 38px M';g.textAlign='left';g.fillText('PRESIDENT',110,1390)}
  });
  const g=new T.Group();const m=box(size[0],.12,size[1],mat('#f4ecd9'));m.material=[mat('#d9cfb8'),mat('#d9cfb8'),new T.MeshStandardMaterial({map:t,roughness:.9}),mat('#d9cfb8'),mat('#d9cfb8'),mat('#d9cfb8')];g.add(m);return g}
export function decal(w,h,W,H,f,o={}){const m=new T.Mesh(new T.PlaneGeometry(w,h),new T.MeshStandardMaterial({map:canvasTex(W,H,f),transparent:true,roughness:.9,polygonOffset:true,polygonOffsetFactor:-2,...o}));return m}
export const stampDecal=(txt,col,w=5,sub)=>decal(w,w*.42,1000,420,(g,W,H)=>{g.strokeStyle=g.fillStyle=col;g.lineWidth=22;g.beginPath();g.roundRect(20,20,W-40,H-40,40);g.stroke();g.textAlign='center';g.textBaseline='middle';const z=Math.min(230,1500/txt.length)*(sub?.86:1);g.font=`800 ${z}px M`;g.fillText(txt,W/2,sub?H*.37:H*.53);if(sub){g.font='800 92px M';g.fillText(sub,W/2,H*.79)}});
export function trees(scene,pts,seed=4){const r=rng(seed),n=pts.length,a=new T.InstancedMesh(new T.IcosahedronGeometry(1,1),mat('#1f4a33',{flatShading:true}),n),b=new T.InstancedMesh(new T.CylinderGeometry(.13,.18,1.6,6),mat('#3a2a1c'),n),m=new T.Matrix4,q=new T.Quaternion;
  pts.forEach(([x,z],i)=>{const s=.85+r()*.6;q.setFromEuler(new T.Euler(0,r()*6,0));a.setMatrixAt(i,m.compose(new T.Vector3(x,1.5+s*.75,z),q,new T.Vector3(s,s*1.05,s)));b.setMatrixAt(i,m.compose(new T.Vector3(x,.8,z),q,new T.Vector3(1,1,1)));a.setColorAt(i,new T.Color('#1f4a33').offsetHSL(0,0,(r()-.5)*.05))});a.castShadow=true;scene.add(a,b)}
export function city(scene,keep,seed=7,R=170){const r=rng(seed),L=[],W=[];for(let x=-R;x<=R;x+=11)for(let z=-R;z<=R;z+=11){if(!keep(x,z))continue;const w=6.5+r()*2.5,d=6.5+r()*2.5,h=1.6+r()*r()*7;L.push([x,z,w,h,d]);
   for(let k=0;k<h*5;k++){const s=r()*4|0,u=(r()-.5)*.86,y=(.15+r()*.75)*h;W.push(s==0?[x+u*w,y,z+d/2+.02,0]:s==1?[x+u*w,y,z-d/2-.02,0]:s==2?[x+w/2+.02,y,z+u*d,1]:[x-w/2-.02,y,z+u*d,1])}}
  const m=new T.Matrix4,b=new T.InstancedMesh(new T.BoxGeometry(1,1,1),mat('#1a2540'),L.length),q=new T.Quaternion;L.forEach(([x,z,w,h,d],i)=>b.setMatrixAt(i,m.compose(new T.Vector3(x,h/2,z),q,new T.Vector3(w,h,d))));b.castShadow=b.receiveShadow=true;
  const wi=new T.InstancedMesh(new T.BoxGeometry(.5,.34,.05),new T.MeshBasicMaterial({color:'#ffffff'}),W.length),q2=new T.Quaternion().setFromEuler(new T.Euler(0,Math.PI/2,0));W.forEach(([x,y,z,s],i)=>{wi.setMatrixAt(i,m.compose(new T.Vector3(x,y,z),s?q2:q,new T.Vector3(1,1,1)));wi.setColorAt(i,new T.Color(r()<.7?'#e8b878':'#9db4d8').multiplyScalar(.55+r()*.45))});scene.add(b,wi)}
// standing water: soft ripple rings and long broken reflections of warm windows, drifting slowly. Things stand in it, not on it.
export function water(w,d,y=1,col='#3c4c60',lights=true){const g=new T.Group(),r=rng(17),tex=canvasTex(1024,1024,(c,W,H)=>{c.fillStyle=col;c.fillRect(0,0,W,H);
    for(let i=0;i<26;i++){const x=r()*W,yy=r()*H,a=90+r()*150,q=c.createRadialGradient(x,yy,0,x,yy,a);q.addColorStop(0,i%2?'rgba(120,140,170,.20)':'rgba(16,20,30,.22)');q.addColorStop(1,'rgba(0,0,0,0)');c.fillStyle=q;c.save();c.translate(0,yy*.6);c.scale(1,.4);c.fillRect(0,yy-a,W,2*a);c.restore()}
    c.filter='blur(3px)';for(let i=0;i<46;i++){const x=80+r()*(W-160),yy=40+r()*(H-80),a=40+r()*90;c.strokeStyle=i%3?'rgba(190,175,150,.20)':'rgba(8,8,12,.30)';c.lineWidth=5+r()*6;c.beginPath();c.moveTo(x-a,yy);c.quadraticCurveTo(x-a/2,yy-12,x,yy);c.quadraticCurveTo(x+a/2,yy+12,x+a,yy);c.stroke()}c.filter='none'});
  tex.wrapS=tex.wrapT=T.RepeatWrapping;tex.repeat.set(w/26,d/26);const m=mesh(new T.PlaneGeometry(w,d),new T.MeshStandardMaterial({map:tex,roughness:.3,emissive:'#fff',emissiveMap:tex,emissiveIntensity:.3}),[0,y,0],[-Math.PI/2,0,0]);m.castShadow=m.receiveShadow=false;g.add(m);const L=[];
  if(lights){const N=Math.min(16,Math.round(w/5));for(let i=0;i<N;i++){const x=(i+.5)/N*w-w/2+(r()-.5)*2.4,long=13+r()*8|0,wide=1.1+r()*1.1;for(let j=0;j<long;j++){const k=j/long,s=mesh(new T.CircleGeometry(.5,14),new T.MeshBasicMaterial({color:i%4==3?'#a9c4ea':'#ffc97e',transparent:true,opacity:.8*(1-k)*(1-k)+.08,depthWrite:false}),[x,y+.03,-d/2+d*.17+j*1.25],[-Math.PI/2,0,0]);s.scale.set(wide*(1+k*1.1),.62,1);s.castShadow=s.receiveShadow=false;g.add(s);L.push([s,x,i*1.7+j*.9,.12+k*.3])}}}
  g.traverse(o=>o.userData.water=true);g.level=y;g.flow=t=>{tex.offset.set(t*.01,Math.sin(t*.5)*.006);L.forEach(([s,x,p,a])=>{s.position.x=x+Math.sin(t*1.3+p)*a})};return g}
// the pale line where water meets a wall, a post or a leg
export function wake(rad,y=1){const g=new T.Group();for(const[a,o]of[[1,.20],[1.45,.08]]){const m=mesh(new T.RingGeometry(rad*a,rad*a+.13,40),new T.MeshBasicMaterial({color:'#b9cfe6',transparent:true,opacity:o,depthWrite:false}),[0,y+.045,0],[-Math.PI/2,0,0]);m.castShadow=m.receiveShadow=false;g.add(m)}g.traverse(o=>o.userData.water=true);return g}
// glowing road along a curve; head 0..1 = lit fraction, colour uniform
export function road(scene,pts,w=4,col=C.amber){const c=new T.CatmullRomCurve3(pts.map(p=>new T.Vector3(...p)),false,'centripetal'),N=160,pos=[],uv=[],ix=[];
  for(let i=0;i<=N;i++){const p=c.getPointAt(i/N),t=c.getTangentAt(i/N),nx=-t.z,nz=t.x,l=Math.hypot(nx,nz);for(const s of[-1,1]){pos.push(p.x+s*nx/l*w/2,.06+p.y,p.z+s*nz/l*w/2);uv.push((s+1)/2,i/N)}if(i<N){const a=i*2;ix.push(a,a+1,a+2,a+1,a+3,a+2)}}
  const g=new T.BufferGeometry;g.setAttribute('position',new T.Float32BufferAttribute(pos,3));g.setAttribute('uv',new T.Float32BufferAttribute(uv,2));g.setIndex(ix);
  const u={head:{value:1},t:{value:0},col:{value:new T.Color(col)},len:{value:c.getLength()}};
  const m=new T.ShaderMaterial({side:T.DoubleSide,uniforms:u,vertexShader:'varying vec2 v;void main(){v=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
   fragmentShader:`varying vec2 v;uniform float head,t,len;uniform vec3 col;void main(){float d=v.y*len;float e=1.-abs(v.x-.5)*2.;float lit=smoothstep(head+.01,head-.01,v.y);float edge=smoothstep(.13,.03,e);float pulse=smoothstep(.55,1.,sin(d*.55-t*7.)*.5+.5);float dash=step(abs(v.x-.5),.022)*step(.5,fract(d/2.4));vec3 b=vec3(.012,.017,.03)+dash*vec3(.45,.4,.32)*.5;vec3 g=col*(edge*2.1+pulse*.55*e+.05);gl_FragColor=vec4(mix(b,b+g,lit),1.);
   #include <colorspace_fragment>
   }`});const o=new T.Mesh(g,m);scene.add(o);o.curve=c;o.u=u;return o}
export function lamps(scene0,curve,n,off=3){const scene={add:(...o)=>o.forEach(x=>{x.userData.lamp=true;scene0.add(x)})};const pm=mat('#0a0f1a'),gm=new T.MeshBasicMaterial({color:new T.Color('#ffe2b0').multiplyScalar(1.25)});for(let i=0;i<n;i++)for(const s of[-1,1]){const p=curve.getPointAt((i+.5)/n),t=curve.getTangentAt((i+.5)/n);const x=p.x-t.z*off*s,z=p.z+t.x*off*s;scene.add(cyl(.07,.09,2.6,pm,[x,1.3,z],undefined,8),mesh(new T.SphereGeometry(.26,12,8),gm,[x,2.75,z]))}}
// generic figure with a plain drawn face (two dots, brows, a line for a mouth), nobody's likeness; barong or staff polo.
// mood(k): -1 worried, 0 calm, 1 relieved. arm(side, x, z): a pose; walk() leaves an arm that is posed alone.
export function person(kind='barong',wear=''){const g=new T.Group();g.figure=true;const skin=mat('#a9714b',{emissive:'#a9714b',emissiveIntensity:.16}),head=new T.Group(),dark=mat('#17100c'),top=mat(wear||(kind=='barong'?'#e9dfc6':kind=='terno'?'#7d9bb8':'#27406e'),{roughness:.6}),tr=mat('#141b2b'),hair=mat('#15110f');
  g.add(mesh(new T.CapsuleGeometry(.52,.95,6,16),top,[0,1.95,0]),head);head.position.y=2.8;head.add(mesh(new T.SphereGeometry(.46,24,16),skin,[0,.4,0]),mesh(new T.SphereGeometry(.485,24,12,0,7,0,1.5),hair,[0,.43,-.03],[-.42,0,0]));
  const eyes=[-1,1].map(s=>mesh(new T.SphereGeometry(.056,10,8),dark,[s*.165,.4,.425])),brows=[-1,1].map(s=>mesh(new T.BoxGeometry(.17,.036,.04),dark,[s*.17,.535,.435])),lips=mesh(new T.TorusGeometry(.1,.02,6,14,Math.PI),dark,[0,.215,.425]);for(const x of[...eyes,...brows,lips]){x.castShadow=false;head.add(x)}
  g.mood=k=>{brows.forEach((b,i)=>{b.rotation.z=(i?1:-1)*Math.min(0,k)*.5;b.position.y=.535+Math.abs(k)*.02});lips.scale.y=Math.abs(k)<.12?.12:k>0?-k*1.05:-k*.8;lips.position.y=.215-Math.min(0,k)*-.05+Math.max(0,k)*.03};g.mood(0);
  g.sleep=()=>{eyes.forEach(e=>e.scale.set(1.5,.25,1));brows.forEach(b=>b.visible=false)};g.nod=(x,y=0,z=0)=>head.rotation.set(x,y,z);
  if(kind=='barong'){g.add(box(.2,1.15,.04,mat('#d2c39c'),[0,2.05,.515]));}
  if(kind=='girl'){g.add(cyl(.42,.86,1.25,top,[0,1.3,0]));for(const s of[-1,1]){const h=mesh(new T.SphereGeometry(.2,14,10),hair,[s*.5,.5,-.12]);h.scale.set(1,1.35,1);head.add(h)}}
  if(kind=='terno'){const d=mat(wear||'#7d9bb8',{roughness:.7});g.add(cyl(.42,1,1.9,d,[0,.98,0]));head.add(mesh(new T.SphereGeometry(.3,16,12),hair,[0,.98,-.14]));for(const s of[-1,1]){const w=mesh(new T.SphereGeometry(.42,16,12),mat('#e9dfc6'),[s*.6,2.42,0]);w.scale.set(.6,.9,.45);g.add(w)}}
  const L=[];for(const s of[-1,1]){const l=new T.Group();l.position.set(s*.23,1.2,0);l.add(cyl(.19,.16,1.2,tr,[0,-.6,0]),box(.27,.16,.46,mat('#0a0a0c'),[0,-1.12,.09],undefined,.05));g.add(l);L.push(l);const a=new T.Group();a.position.set(s*.56,2.45,0);a.rotation.z=s*.16;a.add(mesh(new T.CapsuleGeometry(.15,.8,4,10),top,[0,-.45,0]),mesh(new T.SphereGeometry(.16,12,8),skin,[0,-1.05,0]));g.add(a);L.push(a)}
  const held=[false,false];g.arm=(s,x,z)=>{held[s<0?0:1]=true;L[s<0?1:3].rotation.set(x,0,z)};
  g.raise=k=>{L[3].rotation.z=lerp(.16,2.7,k)};
  const step=kind=='terno'?.2:.55;g.walk=p=>{L[0].rotation.x=Math.sin(p)*step;L[2].rotation.x=-Math.sin(p)*step;if(!held[0])L[1].rotation.x=-Math.sin(p)*.45;if(!held[1])L[3].rotation.x=Math.sin(p)*.45;g.position.y=Math.abs(Math.cos(p))*.06};return g}
// what a figure can feel: whole-body poses, for the library's person and for the one inside an item built for a script (2026-12-29:
// the same sad face with hanging arms in every picture was the weakest part of two Shorts running)
export function acts(p){const rx=p.rotation.x,lean=k=>{p.rotation.x=rx+k};return {
  worry:(k,t)=>{p.mood(-k);p.arm(1,-1.82*k,-.5*k);p.nod(.14*k,Math.sin(t*2.6)*.14*k,.1*k)},
  relief:k=>{p.mood(lerp(-1,1,k));p.arm(1,-.4*Math.sin(Math.PI*k),.16);p.nod(-.1*k)},
  look_down:(k,t)=>{p.mood(-.6*k);p.nod(.62*k,Math.sin(t*1.6)*.12*k);lean(.1*k);for(const s of[-1,1])p.arm(s,-.12*k,s*(.16+.42*k))},
  stunned:(k,t)=>{const q=Math.min(1,k*2.2);p.mood(-q);p.nod(-.2*q,Math.sin(t*3)*.05*q);lean(-.09*q);for(const s of[-1,1])p.arm(s,-2.95*q,s*(.16-.32*q))},
  slump:(k,t)=>{p.mood(-k);p.nod(.5*k,Math.sin(t*1.2)*.05*k,.07*k);lean(.2*k);for(const s of[-1,1])p.arm(s,-.34*k,s*(.16-.12*k))}}}
// a school bag whose straps lie on the body: from the bag over the shoulder, down the chest and back under the arm
export function pack(p,colour='#c8402f'){const m=mat(colour),dark=mat(new T.Color(colour).multiplyScalar(.72));p.add(box(1,1.25,.56,m,[0,2.02,-.78],undefined,.18),box(.7,.5,.16,dark,[0,1.8,-1.08],undefined,.08));
  for(const s of[-1,1]){const c=new T.CatmullRomCurve3([[.27,2.42,-.56],[.27,2.74,-.36],[.27,2.88,-.02],[.27,2.76,.31],[.28,2.42,.45],[.3,2.05,.44],[.38,1.72,.37],[.53,1.55,.06],[.42,1.55,-.52]].map(([x,y,z])=>new T.Vector3(s*x,y,z)));p.add(mesh(new T.TubeGeometry(c,40,.07,8),dark))}return p}
export function flag(){const g=new T.Group();g.add(cyl(.05,.07,6,mat('#c9c9c9',{metalness:.5,roughness:.4}),[0,3,0],undefined,8));
  const t=canvasTex(600,300,(c)=>{c.fillStyle='#0038a8';c.fillRect(0,0,600,150);c.fillStyle='#ce1126';c.fillRect(0,150,600,150);c.fillStyle='#fff';c.beginPath();c.moveTo(0,0);c.lineTo(260,150);c.lineTo(0,300);c.fill();c.fillStyle='#fcd116';c.beginPath();c.arc(87,150,30,0,7);c.fill();for(let i=0;i<8;i++){c.save();c.translate(87,150);c.rotate(i*Math.PI/4);c.fillRect(-7,-56,14,26);c.restore()}for(const[x,y]of[[26,40],[26,260],[215,150]]){c.beginPath();for(let i=0;i<10;i++){const a=-Math.PI/2+i*Math.PI/5,r=i%2?6:15;c.lineTo(x+Math.cos(a)*r,y+Math.sin(a)*r)}c.fill()}});
  const geo=new T.PlaneGeometry(3,1.5,18,4),m=new T.Mesh(geo,new T.MeshStandardMaterial({map:t,side:T.DoubleSide,roughness:.9,emissive:'#fff',emissiveMap:t,emissiveIntensity:.35}));m.position.set(1.52,5.15,0);g.add(m);const o=geo.attributes.position.array.slice();g.wave=t=>{const a=geo.attributes.position.array;for(let i=0;i<a.length;i+=3)a[i+2]=Math.sin(o[i]*2.4-t*5)*.13*(o[i]+1.5)/1.5;geo.attributes.position.needsUpdate=true};return g}
