import * as T from 'three';
import {EffectComposer} from 'three/addons/postprocessing/EffectComposer.js';
import {RenderPass} from 'three/addons/postprocessing/RenderPass.js';
import {UnrealBloomPass} from 'three/addons/postprocessing/UnrealBloomPass.js';
import {OutputPass} from 'three/addons/postprocessing/OutputPass.js';
import * as K from '/city/kit.js';import * as B from '/city/buildings.js';
const Q=new URLSearchParams(location.search),SH=+(Q.get('shadow')??4096),SM=+(Q.get('samples')??4);
const {C,ss,lerp,clamp,pop,mat,box,cyl,mesh}=K,W=1080,H=1920,$=s=>document.querySelector(s);
const TM=await(await fetch('timing.json')).json(),AN=TM.anchors;const warp=x=>{let i=1;while(i<AN.length-1&&x>=AN[i][0])i++;const[a,b]=[AN[i-1],AN[i]];return b[1]-(b[1]-a[1])*(b[0]-x)/(b[0]-a[0])},unwarp=y=>{let i=1;while(i<AN.length-1&&y>=AN[i][1])i++;const[a,b]=[AN[i-1],AN[i]];return b[0]-(b[0]-a[0])*(b[1]-y)/(b[1]-a[1])};
await document.fonts.load('800 60px M');
const R=new T.WebGLRenderer({antialias:false,preserveDrawingBuffer:true});R.setSize(W,H);R.shadowMap.enabled=true;R.shadowMap.type=T.PCFShadowMap;R.toneMapping=T.ACESFilmicToneMapping;R.toneMappingExposure=1.25;document.body.prepend(R.domElement);
const cam=new T.PerspectiveCamera(38,W/H,.1,600);
const sky=K.canvasTex(8,512,(g,w,h)=>{const a=g.createLinearGradient(0,0,0,h);a.addColorStop(0,'#070c18');a.addColorStop(.42,'#101d38');a.addColorStop(.5,'#33426a');a.addColorStop(.56,'#0f1a30');a.addColorStop(1,'#0a1120');g.fillStyle=a;g.fillRect(0,0,w,h)});
function stage(key,amb,fog){const s=new T.Scene();s.background=new T.Color(fog);s.fog=new T.Fog(fog,90,260);s.add(new T.HemisphereLight('#8fa8e0','#2a2018',amb));const d=new T.DirectionalLight(key.c,key.i);d.position.set(...key.p);d.castShadow=true;d.shadow.mapSize.set(SH,SH);Object.assign(d.shadow.camera,{left:-key.r,right:key.r,top:key.r,bottom:-key.r,near:1,far:260});d.shadow.bias=-.0006;d.shadow.normalBias=.05;s.add(d,d.target);s.key=d;return s}

/* ---------- WORLD: House (left), Senate (right), Palace (top) joined by one road ---------- */
const world=stage({c:'#ffe3bf',i:1.9,p:[-60,85,70],r:120},1.05,'#0c1528');
const dome=new T.Mesh(new T.SphereGeometry(280,32,24),new T.MeshBasicMaterial({map:sky,side:T.BackSide,fog:false}));world.add(dome);
world.add(box(420,.1,420,mat('#141d30'),[0,-.05,0]));for(let i=-18;i<=18;i++){world.add(box(.5,.02,400,mat('#1e2a44'),[i*11+5.5,.02,0]),box(400,.02,.5,mat('#1e2a44'),[0,.02,i*11+5.5]))}
const HOUSE=[-42,0,30],SEN=[42,0,30],PAL=[0,0,-84];
const bat=B.batasan();bat.position.set(...HOUSE);const sen=B.senado();sen.position.set(...SEN);sen.scale.setScalar(.9);const pal=B.palasyo();pal.position.set(...PAL);pal.scale.setScalar(1.25);world.add(bat,sen,pal);
for(const p of[HOUSE,SEN])for(const z of[27,34])for(const x of[-13,13])world.add(box(21,1.1,1.5,mat('#28553a',{flatShading:true}),[p[0]+x,.6,p[2]+z]));
for(const p of[HOUSE,SEN])world.add(box(62,.06,44,mat('#1f4030'),[p[0],.04,p[2]+27]));world.add(box(80,.06,40,mat('#1a3527'),[0,.04,-92]));
const wcal=new T.Group();const hemi=world.children.find(o=>o.isHemisphereLight);world.add(wcal);
const water=new T.Mesh(new T.PlaneGeometry(420,20,60,3),new T.MeshStandardMaterial({color:'#16365a',roughness:.18,metalness:.55,flatShading:true}));water.rotation.x=-Math.PI/2;water.position.set(0,.12,-58);world.add(water);const wo=water.geometry.attributes.position.array.slice();
world.add(box(9,.5,24,mat('#b5ad9b'),[0,.35,-58]));for(const s of[-1,1]){world.add(box(.4,1,24,mat('#cfc7b5'),[s*4.4,1.1,-58]))}
K.city(world,(x,z)=>!(Math.abs(x)<9&&z<60)&&!(z<-44&&z>-72)&&!(z<=-72&&Math.abs(x)<44&&z>-112)&&!(Math.abs(Math.abs(x)-42)<33&&z>10&&z<54)&&!(Math.abs(x)<44&&z<62&&z>0)&&!(z<4&&z>-14&&Math.abs(x)<50)&&!(z>=54&&z<150&&Math.abs(x)<95));
const tp=[];for(let i=0;i<9;i++)tp.push([-66+i*6,48.5],[18+i*6,48.5]);for(let i=0;i<8;i++)tp.push([-40+i*3.5,-77],[15.5+i*3.5,-77]);for(let i=0;i<7;i++){tp.push([-9,-6-i*5.5]);if(i<3)tp.push([9,-6-i*5.5])};for(let i=0;i<8;i++)tp.push([-70+(i%2)*2,18+i*4],[71-(i%2)*2,18+i*4]);K.trees(world,tp.filter(([x,z])=>!(Math.abs(x)<14&&z<-68)));
for(const[x,z,h]of[[-33,-68,10],[33,-68,11],[-37,-70,8],[37,-69,9],[-57,45,8],[-27,45,7],[66,46,8],[20,46,8]]){const p=B.palm(h);p.position.set(x,0,z);world.add(p)}
const rA=K.road(world,[[-42,0,46],[-20,0,54],[-4,0,38],[0,0,14],[0,0,-10]]),rB=K.road(world,[[42,0,46],[20,0,54],[4,0,38],[0,.01,14],[0,.01,-10]]),rC=K.road(world,[[0,.03,-9],[0,.03,-46.2]],5),rD=K.road(world,[[0,.68,-46],[0,.68,-69.5]],5);
for(const r of[rA,rB])K.lamps(world,r.curve,6,3.1);{const g=new T.Group();world.add(g);K.lamps(g,rC.curve,4,3.7);world.lampC=g;K.lamps(world,rD.curve,2,3.9)}
const bill=K.sheet({head:'CONGRESS OF THE PHILIPPINES',title:'A BILL'});bill.rotation.x=Math.PI/2;bill.traverse(o=>{if(Array.isArray(o.material)){const m=o.material[2];m.emissive.set('#fff');m.emissiveMap=m.map;m.emissiveIntensity=.38}});const billW=new T.Group();billW.add(bill);const halo=new T.Mesh(new T.PlaneGeometry(7.8,10.4),new T.MeshBasicMaterial({color:new T.Color(C.amber).multiplyScalar(1.15)}));halo.position.z=-.12;billW.add(halo);world.add(billW);const wLaw=K.stampDecal('LAW','#0b5a34',6.3,'EVEN UNSIGNED');wLaw.position.set(0,-.3,.22);wLaw.rotation.z=.12;wLaw.material=new T.MeshBasicMaterial({map:wLaw.material.map,transparent:true});billW.add(wLaw);
const ringM=[],rings=[];const ringG=new T.TorusGeometry(4.2,.2,12,48);
for(const[cx,h]of[[-42,0],[42,1]])for(let i=0;i<3;i++){const m=K.glow(C.amber,0);const r=mesh(ringG,m,[cx-9.6+i*9.6,7.6,51]);r.castShadow=false;r.rotation.y=Math.PI/2-.75;world.add(r);rings.push(r);ringM.push(m);const n=K.decal(3.4,2.2,340,220,(q,w,h2)=>{q.fillStyle='#0d1628';q.beginPath();q.roundRect(6,6,w-12,h2-12,40);q.fill();q.strokeStyle='#ffab3d';q.lineWidth=12;q.stroke();q.fillStyle='#ffe9c9';q.font='800 120px M';q.textAlign='center';q.textBaseline='middle';q.fillText(['1st','2nd','3rd'][i],w/2,h2*.55)});n.material=new T.MeshBasicMaterial({map:n.material.map,transparent:true});const tk=K.decal(1.5,1.5,200,200,q=>{q.fillStyle='#23a06a';q.beginPath();q.arc(100,100,92,0,7);q.fill();q.strokeStyle='#fff';q.lineWidth=26;q.lineCap=q.lineJoin='round';q.beginPath();q.moveTo(54,104);q.lineTo(88,138);q.lineTo(148,66);q.stroke()});tk.material=new T.MeshBasicMaterial({map:tk.material.map,transparent:true});tk.position.set(1.75,1.05,.05);n.add(tk);r.tick=tk;n.position.y=6.2;n.rotation.y=-(Math.PI/2-.75)+(cx<0?-.25:.25);r.add(n)}
const crowd=[];for(let i=0;i<5;i++){const p=K.person(['barong','terno','staff','barong','terno'][i]);p.scale.setScalar(1.15);world.add(p);crowd.push(p)}
/* three gates at the palace end */
const gates=[['SIGN','#2f9e6b'],['VETO','#c8402f'],['NO ACTION','#ffab3d']].map(([t,c],i)=>{const g=new T.Group(),x=(i-1)*7.4;for(const s of[-1,1])g.add(cyl(.18,.24,6,mat('#e6dfd0'),[s*2.9,3,0]));g.add(box(6.6,2.1,.4,mat('#0d1628'),[0,6.4,0],undefined,.15));const d=K.decal(6.3,1.85,1000,294,(q,w,h)=>{q.strokeStyle=c;q.lineWidth=14;q.beginPath();q.roundRect(10,10,w-20,h-20,34);q.stroke();q.fillStyle=c;q.font=`800 ${t.length>6?138:176}px M`;q.textAlign='center';q.textBaseline='middle';q.fillText(t,w/2,h*.54)},{emissive:'#fff',emissiveIntensity:.0});d.material=new T.MeshBasicMaterial({map:d.material.map,transparent:true});d.position.set(0,6.4,.23);g.add(d);g.position.set(x,0,-31);world.add(g);
  const r=K.road(world,[[x*.2,.05+i*.01,-46.4],[x*.45,.03,-41],[x,.03,-31],[x*1.25,.03,-20],[x*1.7,.03,-2]],3.5,c);g.r=r;return g});

/* ---------- DESK: heavy dark wood desk, empty chair, tall curtained windows, flags. No person. ---------- */
const desk=stage({c:'#ffd9a6',i:2.1,p:[-9,22,13],r:24},1.35,'#0b1220');desk.key.shadow.camera.updateProjectionMatrix();
const wood=new T.MeshStandardMaterial({map:K.canvasTex(1024,1024,(g,w,h)=>{g.fillStyle='#54291a';g.fillRect(0,0,w,h);const r=K.rng(3);for(let i=0;i<260;i++){g.fillStyle=`rgba(${r()<.5?'22,8,4':'140,78,44'},${.05+r()*.1})`;const y=r()*h;g.fillRect(0,y,w,1+r()*5)}}),roughness:.38});
desk.add(box(40,1,22,wood,[0,-.5,0],undefined,.2),box(39,9,.8,mat('#3a1b0f'),[0,-5.4,10.4]),box(20,.06,14.5,mat('#24504a',{roughness:.95}),[0,.03,1.5]));for(let i=0;i<4;i++)desk.add(box(8,6.4,.3,mat('#4c2516'),[-14.6+i*9.7,-5.4,10.9],undefined,.12));
desk.add(box(90,46,.6,mat('#7a4a30'),[0,12,-26]));
for(const x of[-15,0,15]){desk.add(box(9,27,.3,new T.MeshBasicMaterial({color:'#1b3158'}),[x,13,-25.4]));for(const k of[-1.5,1.5])desk.add(box(.3,27,.5,mat('#d8cdb6'),[x+k*1.1,13,-25.1]));for(const y of[4,12,20])desk.add(box(9,.3,.5,mat('#d8cdb6'),[x,y,-25.1]));
  for(const s of[-1,1])for(let i=0;i<5;i++)desk.add(cyl(.48,.62,29,mat('#a8763a'),[x+s*(4.2+i*.72)-s*0,13,-24.4+(i%2)*.4],undefined,10));for(let i=0;i<5;i++)desk.add(mesh(new T.SphereGeometry(1.35,16,10,0,7,Math.PI/2,Math.PI/2),mat('#b98242'),[x-4.6+i*2.3,26.6,-24]))}
const chair=new T.Group();chair.add(box(8,13,1.4,mat('#5a1f1c',{roughness:.6}),[0,6.5,0],undefined,.6),box(8.8,.7,1.7,mat('#8a6a35'),[0,13.2,0],undefined,.3));for(let i=0;i<3;i++)for(let k=0;k<4;k++)chair.add(mesh(new T.SphereGeometry(.16,8,6),mat('#8a6a35',{metalness:.5}),[-2.2+i*2.2,3+k*2.6,.74]));chair.position.set(0,-2,-14.5);desk.add(chair);
const df=[-1,1].map(s=>{const f=K.flag();f.scale.setScalar(2.15);f.position.set(s>0?5.2:-11.6,-2.4,-19);desk.add(f);return f});
const lampG=new T.Group();lampG.add(cyl(1.5,1.7,.4,mat(C.brass,{metalness:.7,roughness:.3}),[0,.2,0]),cyl(.2,.2,6,mat(C.brass,{metalness:.7,roughness:.3}),[0,3.2,0]),mesh(new T.CylinderGeometry(1.5,2.7,2.6,28,1,true),new T.MeshBasicMaterial({color:new T.Color('#ffd79a').multiplyScalar(1.0),side:T.DoubleSide}),[0,7,0]));lampG.position.set(-10.5,0,-5);desk.add(lampG);const lp=new T.PointLight('#ffbf73',260,40,1.7);lp.position.set(-10.5,6.6,-4.6);desk.add(lp);
const dBill=K.sheet({head:'CONGRESS OF THE PHILIPPINES',title:'A BILL'});dBill.position.set(-.6,.14,3.6);desk.add(dBill);const folder=box(9,.1,11.2,mat('#22365c'),[-.6,.07,3.6],undefined,.04);desk.add(folder);
const signGlow=new T.Mesh(new T.PlaneGeometry(3.7,.9),new T.MeshBasicMaterial({color:C.amber,transparent:true,opacity:0}));signGlow.rotation.x=-Math.PI/2;signGlow.position.set(-1.85,.23,7.3);desk.add(signGlow);
const pen=new T.Group();pen.add(cyl(.17,.17,3.6,mat('#0c0f16',{roughness:.25}),[0,1.9,0]),cyl(.175,.175,.25,mat(C.brass,{metalness:.8,roughness:.25}),[0,1.6,0]),mesh(new T.ConeGeometry(.16,.55,16),mat(C.brass,{metalness:.8,roughness:.25}),[0,-.18,0],[Math.PI,0,0]));desk.add(pen);
const stL=K.stampDecal('LAW','#23815a',6,'EVEN UNSIGNED'),stS=K.stampDecal('LAW','#23815a',5.4),stV=K.stampDecal('VETO','#c8402f',5.1);for(const s of[stL,stS,stV]){s.rotation.set(-Math.PI/2,0,.14);s.position.set(-.2,.24,3.9);desk.add(s)}
const sig=K.decal(3.5,1,700,200,(g)=>{g.strokeStyle='#1c3f8f';g.lineWidth=12;g.lineCap='round';g.beginPath();g.moveTo(20,130);g.bezierCurveTo(120,-40,150,230,240,90);g.bezierCurveTo(300,10,330,190,420,100);g.bezierCurveTo(500,30,520,170,680,80);g.stroke()});sig.rotation.x=-Math.PI/2;sig.position.set(-1.9,.24,6.75);desk.add(sig);
const stamper=new T.Group();stamper.add(box(6,1.5,3,mat('#0d0d11',{roughness:.2}),[0,1.2,0],undefined,.25),box(5.8,.36,2.8,mat('#c8402f'),[0,.3,0],undefined,.1),cyl(.5,.8,2.6,mat(C.brass,{metalness:.7,roughness:.3}),[0,3.2,0]),mesh(new T.SphereGeometry(1.15,24,16),mat('#0d0d11',{roughness:.2}),[0,5.1,0]));desk.add(stamper);
/* calendar block: a face per number, drawn on demand */
const calC=document.createElement('canvas');calC.width=700;calC.height=760;const calT=new T.CanvasTexture(calC);calT.colorSpace=T.SRGBColorSpace;calT.anisotropy=8;let calN=null;
function calSet(n){if(calN===n)return;calN=n;const g=calC.getContext('2d');g.fillStyle='#f4ecd9';g.fillRect(0,0,700,760);g.fillStyle='#c8402f';g.fillRect(0,0,700,190);g.fillStyle='#fff';g.textAlign='center';g.font='800 118px M';g.fillText('DAY',350,137);g.fillStyle='#14233f';g.font='800 430px M';g.fillText(n,350,620);calT.needsUpdate=true}
const cal=new T.Group();{const s='#e9dfc8',b=box(6,6.5,1.2,mat(s),[0,3.4,0]);b.material=[0,1,2,3,4,5].map(i=>i==4?new T.MeshStandardMaterial({map:calT,roughness:.9}):mat(s));cal.add(b,box(7,.5,3,wood,[0,.2,0],undefined,.1));for(const x of[-1.7,1.7])cal.add(mesh(new T.TorusGeometry(.42,.1,8,20),mat('#c9c9c9',{metalness:.6,roughness:.3}),[x,6.8,.2],[0,Math.PI/2,0]))}cal.position.set(6.6,0,-3.4);cal.rotation.y=-.28;desk.add(cal);{const k=cal.clone();k.position.set(0,2.2,0);k.rotation.y=0;wcal.add(k);for(const x of[-2.4,2.4])wcal.add(cyl(.16,.2,2.4,mat('#e6dfd0'),[x,1.2,0]))}
const ra=K.sheet({head:'REPUBLIC ACT NO.',title:'11898',sub:'PLASTIC PACKAGING WASTE',sign:false,body:['"Lapsed into law on','JUL 23 2022',{t:'without the signature',hot:1},{t:'of the President"',hot:1}]});ra.position.copy(dBill.position);desk.add(ra);
const bottles=new T.Group();for(let i=0;i<5;i++){const c=['#5fb0c9','#e0e6ea','#79c29a','#e0e6ea','#5fb0c9'][i],m=new T.MeshPhysicalMaterial({color:c,roughness:.15,transparent:true,opacity:.62}),g=new T.Group();g.add(cyl(.75,.75,2.6,m,[0,1.35,0]),cyl(.28,.75,.8,m,[0,3.05,0]),cyl(.33,.33,.35,mat(i%2?'#c8402f':'#27406e'),[0,3.6,0]),cyl(.77,.77,.8,mat(i%2?'#27406e':'#e6dfd0'),[0,1.4,0]));g.position.set(3.9+(i%2)*1.55,0,-4.2+(i/2|0)*2.0);g.rotation.y=i;bottles.add(g)}desk.add(bottles);

/* ---------- CHAMBER: 24 seats, tall vertical flag, wood walls ---------- */
const ch=stage({c:'#ffe3bf',i:2.6,p:[-14,40,26],r:40},1.5,'#0b1220');ch.add(box(90,.2,70,mat('#4a2f28'),[0,-.1,0]),box(70,34,1,mat('#6b3f26'),[0,17,-21]));for(let i=0;i<18;i++)ch.add(box(.35,34,.5,mat('#8a5634'),[-32+i*3.8,17,-20.3]));
{const t=K.canvasTex(400,900,g=>{g.fillStyle='#0038a8';g.fillRect(0,0,200,900);g.fillStyle='#ce1126';g.fillRect(200,0,200,900);g.fillStyle='#fff';g.beginPath();g.moveTo(0,0);g.lineTo(400,0);g.lineTo(200,346);g.fill();g.fillStyle='#fcd116';g.beginPath();g.arc(200,118,38,0,7);g.fill();for(let i=0;i<8;i++){g.save();g.translate(200,118);g.rotate(i*Math.PI/4);g.fillRect(-8,-72,16,34);g.restore()}for(const[x,y]of[[44,30],[356,30],[200,285]]){g.beginPath();for(let i=0;i<10;i++){const a=-Math.PI/2+i*Math.PI/5,r=i%2?9:22;g.lineTo(x+Math.cos(a)*r,y+Math.sin(a)*r)}g.fill()}});const f=new T.Mesh(new T.PlaneGeometry(8.4,18.9),new T.MeshStandardMaterial({map:t,roughness:.95}));f.position.set(0,16.5,-19.8);ch.add(f)}
ch.add(box(12,3,3.4,wood,[0,1.5,-13],undefined,.15),box(5,4.6,2.4,wood,[0,2.3,-9.6],undefined,.15));
const cBill=K.sheet({head:'CONGRESS OF THE PHILIPPINES',title:'A BILL'});cBill.rotation.x=.95;cBill.scale.setScalar(.62);const cStamp=K.stampDecal('VETO','#c8402f',5.6);cStamp.rotation.set(-Math.PI/2,0,.14);cStamp.position.set(0,.2,.2);cBill.add(cStamp);ch.add(cBill);const seats=[];[[8,9.5],[16,14.5]].forEach(([n,r])=>{for(let i=0;i<n;i++){const a=Math.PI*(.06+.88*i/(n-1)),x=-Math.cos(a)*r,z=Math.sin(a)*r-7,g=new T.Group(),m=new T.MeshStandardMaterial({color:'#4d5364',roughness:.6,emissive:C.amber,emissiveIntensity:0});const top=box(2.15,.22,1.2,m,[0,1.5,-1.1],undefined,.05);g.add(box(2.15,1.5,1,mat('#4c2516'),[0,.75,-1.1],undefined,.06),top);const p=K.person(['barong','staff','terno','barong','barong'][(i+(r>10?2:0))%5]);p.scale.setScalar(.78);p.position.y=-.25;g.add(p);g.position.set(x,r>10?1:0,z);if(r>10)ch.add(box(3,1,3.4,mat('#331f1c'),[x,.5,z],[0,Math.atan2(-x,-(z+9)),0]));g.lookAt(0,r>10?1:0,-9);p.rotation.y=0;ch.add(g);seats.push({g,m,p,a})}});seats.sort((p,q)=>p.a-q.a);

/* ---------- SHOTS ---------- */
export const DUR=TM.total;window.DUR=DUR;
const V=(a,b,k)=>a.map((v,i)=>lerp(v,b[i],k));
const cams=[ // t0,t1,scene, pos a->b, look a->b, fov
 [0,3.7,'desk',[3.2,15.5,28.5],[2.6,13,25.5],[1.7,2.8,-.5],[1.7,2.4,.4],50],
 [3.7,5.9,'world',[-72,14,116],[-62,11,105],[-42,11.5,42],[-42,11.5,42],53],
 [5.9,8.0,'world',[70,13,116],[60,10,105],[42,11.5,42],[42,11.5,42],53],
 [8.0,11.3,'world',[0,50,70],[0,34,40],[0,14,-16],[0,10,-40],52],
 [11.3,13.6,'desk',[-6,13,22],[-4.6,11,19.5],[-.8,.4,3],[-.8,.2,4],46],
 [13.6,16.4,'desk',[5.5,13.5,23],[4,12,20.5],[0,2,2],[-.2,1.2,3],46],
 [16.4,21.4,'ch',[9,37,47],[0,35,46],[0,-1.5,-3],[0,-2,-3],55],
 [21.4,23.6,'desk',[-9,7,19],[-7,5.6,16],[1.4,2.4,-2],[1.4,2.4,-2],48],
 [23.6,28.4,'world',[-1,22,13],[0,25,16],[2,10.5,-50],[2,10,-50],50],
 [28.4,31.2,'world',[3.4,8.4,-2.5],[1.4,8,-5],[.2,8.3,-30],[0,8.3,-30],47],
 [31.2,35.6,'desk',[5.2,16,20.5],[1.3,11.8,16.6],[1.05,.4,2.0],[.75,.4,2.6],54],
 [35.6,40,'world',[-22,44,86],[2,30,42],[0,10,-22],[2,9,-44],50]];
const CT=["Kahit *hindi* pirmahan ng Pangulo,|pwedeng maging *batas* ang isang bill.", "*Tatlong* yugto, o reading, sa House,", "at tatlong reading din sa *Senado.*", "Kapag pasado sa dalawa,|sa *Pangulo* naman.|*Tatlo* ang pwedeng mangyari.", "Kapag *pinirmahan* niya,|*batas* na.", "Kapag ni-veto o *tinanggihan* niya,|balik sa *Kongreso.*", "Para maging *batas* pa rin,|kailangan ang *two-thirds*|ng lahat ng *miyembro*|ng bawat kapulungan.|Sa Senado, *sixteen.*", "O kaya, *wala* siyang ginawa.", "Kapag *thirty days* na|mula nang matanggap niya ang bill,|at wala pa ring *veto,*", "*batas* na ito,|na parang *pinirmahan* niya.", "Nangyari na 'yan noong *2022,*|sa batas tungkol sa|*plastic* packaging waste.", "Kaya hindi lang *pirma*|ang dapat bantayan.|*Bilangin* din ang mga *araw.*"];
const CAPS=[];CT.forEach((l,i)=>{let k=0,key=false;for(const part of l.split('|')){const ws=part.split(' ').map(x=>{if(x.startsWith('*'))key=true;const o={x:x.replace(/\*/g,''),key,t:TM.words[i][k][1]};if(o.x!==TM.words[i][k][0])throw Error('caption word differs from the voice: '+o.x+' / '+TM.words[i][k][0]);k++;if(x.replace(/[.,]$/,'').endsWith('*')||x.endsWith('*'))key=false;return o});CAPS.push(ws)}if(k!==TM.words[i].length)throw Error('caption line '+(i+1)+' has '+k+' words, voice '+TM.words[i].length)});
{let n=0;CT.forEach((l,i)=>{CAPS[n][0].t=unwarp(cams[i][0])+.05;n+=l.split('|').length})}
window.CAPS=CAPS;
const SRC=[[0,3.7,'1987 Constitution, Art. VI, Sec. 27(1)'],[3.7,8,'1987 Constitution, Art. VI, Sec. 26(2)'],[8,16.4,'1987 Constitution, Art. VI, Sec. 27(1)'],[16.4,21.4,'1987 Constitution, Art. VI, Secs. 2, 27(1)'],[21.4,31.2,'1987 Constitution, Art. VI, Sec. 27(1)'],[31.2,35.6,'Republic Act 11898, note on the Act'],[35.6,40,'1987 Constitution, Art. VI, Sec. 27(1)']];
const LAB=[[3.9,5.9,'HOUSE',[-42,16,30],''],[6.1,8,'SENATE',[42,16.8,26],''],[8.4,11.3,'PALACE',[0,20,-80],''],[21.6,23.6,'NO ACTION',[-.4,.3,5.4],''],[23.8,28.4,'PALACE',[0,20.5,-78],''],[36.2,40,'PALACE',[0,20.5,-78],'']];
const scenes={world,desk,ch};
const SPLIT={0:[1.9,[-3.6,12.4,17.5],[-2.4,10.6,15.4],[-.4,.6,4.0],[-.4,.5,4.2],44],3:[9.45,[0,25,22],[0,15,13],[0,9,-44],[0,8.5,-50],52]};
const rt=new T.WebGLRenderTarget(W,H,{type:T.HalfFloatType,samples:SM}),comp=new EffectComposer(R,rt),rp=new RenderPass(world,cam);comp.addPass(rp);comp.addPass(new UnrealBloomPass(new T.Vector2(W/2,H/2),.3,.5,.95));comp.addPass(new OutputPass);
const vis=(o,v)=>o.visible=!!v;
window.renderAt=X0=>{
  const T0=clamp(X0,0,DUR-1e-4);const t=Math.min(warp(T0),40-1e-4);const s=cams.findIndex(c=>t<c[1]);let c=cams[s];const sp=SPLIT[s];if(sp)c=t<sp[0]?[c[0],sp[0],...c.slice(2)]:[sp[0],c[1],c[2],...sp.slice(1)];const a0=unwarp(c[0]),a1=unwarp(c[1]),u=(T0-a0)/(a1-a0),k=s==3?u:1-Math.pow(1-u,1.7);
  cam.fov=c[7];cam.position.set(...V(c[3],c[4],k));cam.lookAt(...V(c[5],c[6],k));cam.updateProjectionMatrix();cam.updateMatrixWorld();rp.scene=scenes[c[2]];dome.position.copy(cam.position);
  // world
  for(const r of[rA,rB,rC,rD,...gates.map(g=>g.r)])r.u.t.value=T0;const wa=water.geometry.attributes.position.array;for(let i=0;i<wa.length;i+=3)wa[i+2]=Math.sin(wo[i]*.5+T0*1.4)*.14+Math.cos(wo[i+1]*1.1+wo[i]*.2-T0)*.12;water.geometry.attributes.position.needsUpdate=true;water.geometry.computeVertexNormals();
  [bat.flag,sen.flag,...df].forEach(f=>f.wave(T0));
  rA.u.head.value=ss(5.1,5.9,t);rB.u.head.value=ss(7.2,8,t);rC.u.head.value=rD.u.head.value=s==11||s==8||s==3||s==9?1:0;vis(rA,!(s==3&&t>=9.45));vis(rB,!(s==3&&t>=9.45));vis(world.lampC,s!=3||t<9.45);gates.forEach((g,i)=>{const on=s==3||s==10;vis(g,s==3&&t>=9.45);vis(g.r,s==3&&t>=9.45);g.scale.y=Math.max(.001,pop(9.5+i*.28,t));g.r.u.head.value=ss(9.4+i*.28,10.1+i*.28,t)});vis(rC,s!=3||t<9.45);
  const hs=s==1?0:1,t0=s==1?3.95:6.15,px=(hs?42:-42)+lerp(-18,11,ss(t0,t0+1.75,t));
  rings.forEach((r,i)=>{const own=(i/3|0)==hs,k=i%3,x=(i<3?-42:42)-9.6+k*9.6,hit=(s==1||s==2)&&own?ss(x-1.5,x+1,px):0;vis(r,(s==1||s==2)&&own);ringM[i].emissiveIntensity=.42+hit*.55;ringM[i].emissive.set(C.amber).lerp(new T.Color('#2fd08a'),hit);r.tick.scale.setScalar(Math.max(.001,hit));r.scale.setScalar(1+Math.sin(hit*Math.PI)*.12)});
  if(s==1||s==2){billW.position.set(px,7.6,51);billW.rotation.set(0,-.45*(hs?-1:1)*.8,Math.sin(t*3)*.04);billW.scale.setScalar(.78)}
  if(s==3){const q=ss(7.9,9.42,t);billW.position.set(0,lerp(10,5,q),lerp(4,-74,q));billW.rotation.set(-.12,0,Math.sin(t*3)*.05);billW.scale.setScalar(lerp(1.05,.7,q))}if(s==9){billW.position.set(0,7.6+Math.sin(T0*2)*.12,-30);billW.rotation.set(0,.1,0);billW.scale.setScalar(1.02)}vis(billW,s<3||(s==11&&t<37.8)||s==9||(s==3&&t<9.45));{const q=clamp((t-28.75)/.16);vis(wLaw,s==9&&t>=28.75);wLaw.scale.setScalar(lerp(1.7,1,q));wLaw.material.opacity=q;halo.material.color.set(s==9&&t>28.75?'#2fd08a':C.amber).multiplyScalar(1.15)}
  if(s==11){const q=ss(35.5,37.8,t),p=q<.5?rA.curve.getPointAt(lerp(.5,1,q*2)):new T.Vector3(0,0,lerp(-10,-74,q*2-1));billW.position.set(p.x,lerp(10,6,q),p.z);billW.rotation.set(-.35,0,0);billW.scale.setScalar(lerp(1.05,.8,q));vis(billW,t<37.8)}crowd.forEach((p,i)=>{vis(p,s==1||s==2);const b=hs?42:-42;p.position.set(b-15+((T0*2.2+i*7.3)%32),0,56+(i%3)*2.2);p.rotation.y=Math.PI/2;p.walk(T0*7+i*2)});
  pal.arch.forEach((m,i)=>m.color.set('#ffbf73').multiplyScalar(.5+.55*(s==8||s==11?1:.7)));
  // desk
  const hook=s==0,law=s==9;vis(dBill,s!=10);vis(ra,s==10);vis(bottles,s==10);if(s==10)bottles.children.forEach((b,i)=>{const q=clamp((t-31.45-i*.16)/.3);b.position.y=9*(1-q)*(1-q);b.visible=q>0});vis(cal,s==0&&t<1.9);
  signGlow.material.opacity=hook?.55*(.6+.4*Math.sin(t*5)):s==7?.5*(.5+.5*Math.sin(t*4)):law?.35:0;
  const st=(o,a,on)=>{const q=clamp((t-a)/.16);vis(o,on&&t>=a);o.scale.setScalar(lerp(1.7,1,q));o.material.opacity=q};st(stL,2.6,hook);st(stS,12.75,s==4);vis(stV,s==5&&t>=14.75);stS.position.set(-.2,.24,3.4);
  vis(sig,s==4);sig.scale.x=Math.max(.001,ss(11.6,12.5,t));sig.position.x=-3.6+1.75*sig.scale.x;
  if(s==4&&t<12.75){const q=ss(11.6,12.5,t);pen.position.set(-3.6+3.4*q,.7+Math.abs(Math.sin(q*19))*.12,7.25+Math.sin(q*19)*.25);pen.rotation.set(.45,0,-.5)}else{pen.position.set(s==10?-9:4.5,.32,5.4);pen.rotation.set(Math.PI/2,0,-.35)}
  vis(stamper,s==5);{const a=t-13.6,y=a<.95?lerp(5,1.6,ss(.2,.95,a)):a<1.15?lerp(1.6,.1,(a-.95)/.2):lerp(.1,2.6,ss(1.35,1.75,a));stamper.position.set(-.2+(a>1.45?ss(1.45,2.2,a)*16:0),y,3.9-0);stamper.rotation.y=.14;stamper.scale.setScalar(.84)}
  calSet(s==8?(t>=27.85?31:Math.max(1,Math.min(30,Math.round(lerp(1,30,(t-23.8)/3.5))))):s==11?Math.max(1,Math.min(31,Math.round(lerp(1,31,(t-38.05)/1.3)))):31);
  vis(wcal,s==8||(s==11&&t>=37.75));wcal.position.set(s==8?7.6:9.3,0,s==8?-33:-14);wcal.scale.setScalar(s==8?1.4:2.1*pop(37.75,t)+.001);wcal.rotation.y=s==8?-.16:.05;
  {const dy=s==3?.12:s==8?.5-.5*Math.cos((t-23.6)/4.8*Math.PI*6):0;world.key.intensity=1.9+dy*1.9;hemi.intensity=1.05+dy*1.3;dome.material.color.setRGB(1+dy*1.9,1+dy*1.8,1+dy*1.5);world.fog.color.set('#0c1528').lerp(new T.Color('#52699a'),dy)}
  // chamber
  seats.forEach((q,i)=>{const on=s==6?(t<19?.22*Math.max(0,Math.sin((t-17.6)*5-i*.22))*(t>17.6):0)+ss(19+i*.1,19.12+i*.1,t)*(i<16):0;q.m.emissiveIntensity=on*1.15;q.p.position.y=-.25+on*.45});
  if(s==6){const q=ss(16.3,17.5,t);cBill.position.set(lerp(9,0,q),lerp(17,6.8,q),lerp(16,-9,q));cBill.rotation.z=lerp(-.5,0,q)}
  comp.render();
  // overlay
  let ci=-1;CAPS.forEach((c,i)=>{if(T0>=c[0].t-.05)ci=i});if(ci<0)ci=0;$('#cap').innerHTML=CAPS[ci].map(w=>T0<w.t-.05&&!(ci==0&&w==CAPS[0][0])?`<span style="visibility:hidden">${w.x}</span>`:`<span class="${w.key?'key':''}">${w.x}</span>`).join(' ');
  const sr=SRC.find(c=>t>=c[0]&&t<c[1]);$('#src').textContent=sr?'Source: '+sr[2]:'';
  let L='',D='';for(const[a,b,x,p,cl]of LAB)if(t>=a&&t<b){const v=new T.Vector3(...p).project(cam),X=(v.x+1)*W/2,Y=(1-v.y)*H/2,lx=clamp(X,200,768),ly=Math.max(500,Y-110),q=pop(a,t);D+=`<div class="lab ${cl}" style="left:${lx}px;top:${ly}px;opacity:${q}">${x}</div>`;L+=`<line x1="${lx}" y1="${ly}" x2="${lerp(lx,X,q)}" y2="${lerp(ly,Y,q)}" stroke="#ffab3d" stroke-width="4"/><circle cx="${X}" cy="${Y}" r="${10*q}" fill="#ffab3d"/>`}
  $('#labs').innerHTML=D;$('#lines').innerHTML=L;
  $('#big').innerHTML=s==6&&t>=17.9?(t<19?'2/3<small>OF ALL MEMBERS, EACH HOUSE</small>':`${Math.max(1,Math.min(16,Math.ceil((t-19)/.1)))}<small>OF 24 SENATORS</small>`):'';$('#big').style.top='1150px';
};
window.layoutCheck=()=>{const o=[];for(const e of document.querySelectorAll('#cap span,#src,.lab,#big')){if(!e.textContent||getComputedStyle(e).visibility=='hidden')continue;const r=e.getBoundingClientRect();if(e.id!='big'&&(r.left<50||r.right>918||r.top<200||r.bottom>1540))o.push([e.textContent.slice(0,16),r.left|0,r.right|0,r.top|0,r.bottom|0])}const q=$('#cap').getBoundingClientRect();for(const e of document.querySelectorAll('.lab')){const r=e.getBoundingClientRect();if(r.top<q.bottom+6)o.push(['LABEL ON CAPTION',e.textContent])}return o.length?o:'safe'};
window.ready=true;
