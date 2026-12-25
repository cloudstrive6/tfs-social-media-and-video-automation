import * as T from 'three';
import {C,mat,box,cyl,mesh,flag} from './kit.js';
const win=(c='#ffcf8a',i=1)=>new T.MeshBasicMaterial({color:new T.Color(c).multiplyScalar(i)});
// hipped roof: base w x d, ridge cap cw x cd, height h
export function hip(w,d,cw,cd,h,m,y){const v=[[-w/2,0,d/2],[w/2,0,d/2],[w/2,0,-d/2],[-w/2,0,-d/2],[-cw/2,h,cd/2],[cw/2,h,cd/2],[cw/2,h,-cd/2],[-cw/2,h,-cd/2]],f=[[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7],[4,5,6,7]],p=[];
  for(const q of f)for(const i of[0,1,2,0,2,3])p.push(...v[q[i]]);const g=new T.BufferGeometry;g.setAttribute('position',new T.Float32BufferAttribute(p,3));g.computeVertexNormals();const o=mesh(g,m,[0,y,0]);return o}
// Batasang Pambansa: very wide red hipped roof with raised cap, thick grey band, two piers, dark glass, lawn
export function batasan(){const g=new T.Group(),grey=mat('#b9b2a3'),beige=mat('#a89c86'),red=mat('#a8402c',{flatShading:true}),glass=new T.MeshStandardMaterial({color:'#0d1626',roughness:.25,emissive:'#ffb765',emissiveIntensity:.0});
  g.add(box(46,.6,26,mat('#8d8676'),[0,.3,0]),box(40,6,20,beige,[0,3.6,0]));
  for(const s of[-1,1]){g.add(box(11,4.6,.3,glass,[s*10.2,3.4,10.1]));for(let i=0;i<6;i++)g.add(box(.18,4.6,.5,grey,[s*(5.2+i*2),3.4,10.2]));for(let i=0;i<5;i++)for(let k=0;k<2;k++)g.add(box(1.35,1.5,.1,win('#ffc67e',.75+((i*7+k*3)%4)*.1),[s*(6.2+i*2),2.4+k*2.05,10.32]));g.add(box(4.4,5.6,.4,mat('#b8ab92'),[s*17.6,3.7,10.1]))}
  for(const s of[-1,1])g.add(box(2.1,6.4,2.4,grey,[s*3.6,3.6,11.4],undefined,.1));
  g.add(box(9.6,1.1,3,grey,[0,4.7,12]),box(5,3.2,.2,win('#ffd9a0',.9),[0,2.2,10.35]));
  const seal=cyl(.85,.85,.16,mat('#c79a45',{metalness:.4,roughness:.4}),[0,4.9,13.55],[Math.PI/2,0,0]);g.add(seal);for(let i=0;i<9;i++)g.add(mesh(new T.IcosahedronGeometry(.42,1),mat('#2b5a3c',{flatShading:true}),[-4+i,5.5,12.9]));
  g.add(box(47,2,27,grey,[0,7.4,0]));for(let i=0;i<24;i++)g.add(box(.08,1.7,.1,mat('#8c8576'),[-22.5+i*1.96,7.4,13.52]));
  g.add(hip(45,25,20,6,5.2,red,8.4),box(21,1.3,7,mat('#8f3626'),[0,14.1,0]),hip(22,8,16,3,1,red,14.7));
  const f=flag();f.position.set(-17,0,19);f.scale.setScalar(1.45);g.add(f);g.flag=f;return g}
// Senate at the GSIS building, Pasay: long terraced concrete blocks with window stripes, windowless towers
export function senado(){const g=new T.Group(),con=mat('#aaa79f'),lt=mat('#c4c0b5'),dark=mat('#1a2333');g.add(box(60,.6,24,mat('#77746c'),[0,.3,0]));
  const blk=(x,w,n)=>{for(let k=0;k<n;k++){const d=19-k*2,ww=w-k*.35;g.add(box(ww,1.15,d,dark,[x,1.2+k*2.1,-k*.55]),box(ww+.7,.95,d+.9,k%2?con:lt,[x,2.25+k*2.1,-k*.55]));for(let i=0;i<ww/1.25-1;i++)if((i*7+k*5+(x|0))%3)g.add(box(.8,.62,.08,win((i+k)%5?'#ffc67e':'#c9dcff',.85),[x-ww/2+1.1+i*1.25,1.2+k*2.1,-k*.55+d/2+.05]))}g.add(box(w-n*.35,.4,17-n*2,con,[x,1.6+n*2.1,-n*.55]))};
  blk(-22,12,4);blk(-8,12,6);blk(8,12,6);blk(22,12,4);
  for(const[x,h]of[[-15,13],[0,16.5],[15,13]])g.add(box(3.2,h,15,con,[x,h/2+.5,1.4]),box(3.5,.5,15.4,lt,[x,h+.7,1.4]));
  const f=flag();f.position.set(-25,0,15);f.scale.setScalar(1.45);g.add(f);g.flag=f;return g}
// Malacanang river front: white, central gable, ten dark arches, two corner towers, red hipped roof, water at its foot
export function palasyo(){const g=new T.Group(),wh=mat('#e6dfd0'),wh2=mat('#cfc7b5'),red=mat('#8e2f27',{flatShading:true}),iron=mat('#20242c');
  g.add(box(44,1.2,18,mat('#8f8a7d'),[0,.6,0]),box(40,4,15,wh2,[0,3.2,0]),box(41,.4,16,wh,[0,5.3,0]),box(40,5.4,15,wh,[0,8.1,0]),box(41.4,.5,16.2,wh2,[0,11,0]));
  const arch=(x,y,w,h,z,m)=>{const s=new T.Shape();s.moveTo(-w/2,0);s.lineTo(-w/2,h-w/2);s.absarc(0,h-w/2,w/2,Math.PI,0,true);s.lineTo(w/2,0);const o=new T.Mesh(new T.ShapeGeometry(s,14),m);o.position.set(x,y,z);g.add(o)};
  g.arch=[];for(const s of[-1,1])for(let i=0;i<5;i++){const x=s*(5+i*2.75);arch(x,6,2.3,4.2,7.53,wh2);const m=win('#ffbf73',.85);arch(x,6.1,1.75,3.7,7.56,m);g.arch.push(m);g.add(box(2,.12,.14,iron,[x,7,7.65]),box(.09,3.4,.1,wh,[x,7.6,7.62]));for(let k=0;k<5;k++)g.add(box(.05,.9,.08,iron,[x-.8+k*.4,6.55,7.65]));g.add(box(1.1,1.4,.1,win('#e8a862',.55),[x,3.1,7.55]),mesh(new T.IcosahedronGeometry(.4,1),mat('#28563a',{flatShading:true}),[x+1.35,1.6,8.4]))}
  g.add(box(6,6,1,wh,[0,8.3,7.6]),box(2,2.8,.1,win('#ffd394',.9),[0,7.6,8.15]),box(3.6,.3,1.4,wh2,[0,6.1,8.6]));for(let k=0;k<8;k++)g.add(box(.12,.8,.12,wh,[-1.6+k*.457,6.65,9.2]));g.add(box(3.6,.14,.2,wh,[0,7.1,9.2]));
  const tri=new T.Shape();tri.moveTo(-4.1,0);tri.lineTo(4.1,0);tri.lineTo(0,3);const tg=new T.ExtrudeGeometry(tri,{depth:1.6,bevelEnabled:false});g.add(mesh(tg,wh,[0,11.25,6.7]),cyl(.75,.75,.14,mat('#bda56b'),[0,12.3,8.36],[Math.PI/2,0,0]),mesh(new T.ConeGeometry(.22,1.1,8),wh,[0,14.7,7.5]));
  g.add(hip(39,14.5,20,4,3.8,red,11.3));
  const bal=(w,y,z,n)=>{g.add(box(w,.14,.22,wh,[0,y+.8,z]));for(let i=0;i<=n;i++)g.add(box(.14,.8,.14,wh,[-w/2+i*w/n,y+.4,z]))};bal(40,11.25,8,46);bal(20,15.1,2,22);
  for(const s of[-1,1]){const x=s*21.4;g.add(box(5.6,12.6,7,wh,[x,6.9,5.6]),box(6.2,.5,7.6,wh2,[x,13.3,5.6]));for(let i=0;i<3;i++){const m=win('#ffbf73',.8);g.arch.push(m);arch(x-1.5+i*1.5,7,.95,3.4,9.13,m);g.add(box(.8,1.1,.1,win('#e8a862',.5),[x-1.5+i*1.5,3.4,9.12]))}
    for(let i=0;i<7;i++)g.add(mesh(new T.ConeGeometry(.3,i%3==0?1.5:.9,4),wh,[x-2.7+i*.9,14.1,9.1]),mesh(new T.ConeGeometry(.3,.9,4),wh,[x-2.7+i*.9,14,2.2]));
    g.add(box(6,.4,4,mat('#6b4a33'),[s*17,1.1,11.6]),hip(6.6,4.6,4,1,1.2,red,3.6));g.children.at(-1).position.set(s*17,3.6,11.6);for(const a of[-1,1])for(const b of[-1,1])g.add(cyl(.1,.1,2.5,wh,[s*17+a*2.6,2.4,11.6+b*1.7],undefined,8))}
  return g}
export function palm(h=8){const g=new T.Group();g.add(cyl(.14,.26,h,mat('#5d4a36'),[0,h/2,0],undefined,8));const m=mat('#2c6040',{flatShading:true,side:T.DoubleSide});for(let i=0;i<9;i++){const f=new T.Group();f.rotation.y=i*.7;for(let k=0;k<3;k++){const p=new T.Mesh(new T.PlaneGeometry(1.35,.75-k*.18),m);p.position.set(.6+k*1.15,.12-k*k*.32,0);p.rotation.set(-Math.PI/2+.0,k*.42,0);f.add(p)}f.position.y=h;g.add(f)}return g}
