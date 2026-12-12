import {test} from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import {STLLoader} from "three/addons/loaders/STLLoader.js";
import {W,H,PIXELS,defaults,encode,decode,Writer,readCard,crc,check} from "../src/card.js";
import {impeller,solid,place,Sections,raster} from "../src/mesh.js";
import {parseRecipe,recipe} from "../src/recipe.js";
import {Cycle,Homing,level,focusTilt} from "../src/process.js";

const read=async name=>new Blob([await fs.readFile(new URL("../../examples/"+name,import.meta.url))]);

test("standard CRC32 and long uniform runs",()=>{
  assert.equal(crc(new TextEncoder().encode("123456789")),0xcbf43926);
  const a=new Uint8Array(PIXELS);
  a.fill(145);
  const runs=encode(a);
  assert.equal(runs.length,96);assert.deepEqual(decode(runs),a);
  assert.throws(()=>decode(new Uint8Array([0,0,13])));
  for(let i=0;i<a.length;i++)a[i]=i&255;
  assert.equal(encode(a),a);
});

test("read Python task and compare all pixels to independent STL sections",async()=>{
  const file=await read("DEMO.FDP"),task=await readCard(file);
  const mesh=new STLLoader().parse(await (await read("demo.stl")).arrayBuffer());
  const m=place(solid(mesh.attributes.position.array),task.cfg);
  assert.equal(task.cfg.n,20);assert.equal(task.cfg.h,.05);
  const stack=new Sections(m);
  for(let i=1;i<=20;i++)assert.deepEqual(stack.frame(i),await task.frame(i));
  const bytes=new Uint8Array(await file.arrayBuffer());
  for(const idx of [0,25,63,64,84,file.size-2]){
    const bad=bytes.slice();bad[idx]^=1;
    await assert.rejects(readCard(new Blob([bad])));
  }
  await assert.rejects(readCard(file.slice(0,-1)));
  await assert.rejects(readCard(new Blob([file,"x"])));
});

test("rotation, orientation, active-face sweep, backwards seeking and top partial layer",()=>{
  const xyz=impeller(), mesh=solid(xyz);
  assert.throws(()=>solid(xyz.slice(9)));
  const m=place(mesh,{...defaults,h:.17,rz:60,scale:92});
  assert.equal(m.c.n,78);
  const sections=new Sections(m);
  const first=sections.frame(1);
  const top=sections.frame(78);
  assert.ok(top.some(v=>v));assert.notEqual(crc(first),crc(top));
  assert.deepEqual(sections.frame(1),first);
  assert.equal(first[H/2*W+W/2],0);
  assert.throws(()=>sections.frame(0));
  assert.throws(()=>new Sections(place(mesh,{...defaults,w:20})));
});

test("AA mask and mirrors",()=>{
  const model=place(solid(impeller()),{...defaults,aa:2});
  const edges=new Sections(model).contour(59);
  const frame=raster(edges,model.c),mirrored=raster(edges,{...model.c,mx:true,my:true});
  assert.ok(frame.some(v=>v>0&&v<255));
  assert.deepEqual(frame.reverse(),mirrored);
});

test("geometric checks refuse intersecting volumes",()=>{
  const m=impeller(),both=new Float32Array(m.length*2);
  both.set(m);both.set(m.map((v,i)=>i%3===0?v+1:v),m.length);
  const plane=new Sections(place(solid(both),defaults));
  assert.throws(()=>plane.frame(2),/自交|重叠/);
});

test("standalone task writer, header and records",async()=>{
  const cfg={...defaults,n:2,first:.025};
  const writer=new Writer(cfg),mask=new Uint8Array(PIXELS);
  mask.fill(255,0,65535);mask.fill(79,65536,255777);
  writer.add(mask);
  assert.throws(()=>writer.finish());
  writer.add(mask);
  const file=writer.finish(),task=await readCard(file);
  assert.deepEqual(await task.frame(2),mask);assert.equal(task.cfg.first,.025);
  assert.equal(task.cfg.bottom,2);
  for(const invalid of [{n:0},{h:.0001},{down:0},{w:NaN},{normal:61},{travel:4.9},{pre:-1}])
    assert.throws(()=>check({...cfg,...invalid}));
});

test("absolute Z, stage transitions, final blackout, acceleration",()=>{
  const c={...defaults,n:144},cycle=new Cycle(c);
  assert.equal(cycle.at(0).z,0);
  assert.ok(cycle.spans[0]>60*(c.dip+c.h)/c.down);
  for(const i of [1,8,9,144]){
    for(let j=0;j<6;j++){
      const state=cycle.at(cycle.time(i,j,.5));
      assert.equal(state.i,i);assert.equal(state.stage,j);
      assert.equal(state.lit,j===4);
      assert.equal(state.spans[4],i<=8?5:6);
      if(j>=2)assert.ok(Math.abs(state.z-i*c.h)<1e-8);
    }
  }
  assert.equal(cycle.at(cycle.total).lit,false);
  assert.equal(cycle.at(cycle.total).cured,144);
  const noDip=new Cycle({...c,dip:0,pre:0,post:0,bottom:0});
  assert.equal(noDip.at(noDip.time(9,3,0)).stage,3);
  assert.equal(noDip.at(noDip.total).complete,true);
});

test("home simulation never exposes, balanced screw adjustment",()=>{
  const home=new Homing();
  for(let t=0;t<=home.total;t+=.1){
    const state=home.at(t);assert.equal(state.lit,false);
    assert.ok(state.z>=-8.00001&&state.z<=12);
  }
  assert.ok(Math.abs(home.at(home.total).z)<1e-9);
  const {turns,spread}=level([.12,-.04,-.08],.5);
  assert.equal(spread,.20);
  assert.deepEqual(turns.map(x=>Number(x.toFixed(3))),[-.24,.08,.16]);
  assert.throws(()=>level([1,0,2],0));
});

test("project a measured plane onto the off-axis dry mount",()=>{
  const probes=[[-40,-35],[40,-35],[0,35]],adjusters=[[45,-32],[80,-32],[62.5,32]];
  const plane=([x,y])=>x*.002-y*.003;
  const result=level(probes.map(p=>plane(p)+.54),.5,probes,adjusters);
  result.turns.forEach((v,i)=>assert.ok(Math.abs(.5*v+plane(adjusters[i]))<1e-10));
});

test("focus plane fit separates piston, tilt and twist from the hand slide",()=>{
  const w=37.5,d=28.5,screws=[[-50,-37],[50,-37],[0,57]],pitch=.5;
  const read=(x,y)=>12+.001*x-.002*y+Math.sign(x*y)*.005;
  const a=w*640/1440,b=d*325/810;
  const r=focusTilt([read(-a,b),read(a,b),read(-a,-b),read(a,-b)],w,d,screws,pitch);
  const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-10);
  close(r.piston,12);close(r.sx,.001);close(r.sy,-.002);close(r.residual,.005);
  [.024,.124,-.114].forEach((v,i)=>{close(r.delta[i],v);close(r.turns[i],v/pitch)});
  assert.throws(()=>focusTilt([0,0,0,0],0,d,screws,pitch));
  assert.throws(()=>focusTilt([0,0,0,NaN],w,d,screws,pitch));
});

test("Python parameter format round trip and selective Pi 5 dimensions",async()=>{
  const path=new URL("../../profiles/slicing.example.json",import.meta.url);
  const raw=JSON.parse(await fs.readFile(path,"utf8"));
  assert.deepEqual(recipe(parseRecipe(raw)),raw);
  assert.deepEqual(recipe({...defaults,rx:30,scale:80},false),recipe(defaults));
  assert.throws(()=>parseRecipe({...raw,mirror_x:"false"}));
  assert.throws(()=>parseRecipe({...raw,exposure_s:0}));
  assert.throws(()=>parseRecipe({...raw,step_gpio:12}));
  const machine=JSON.parse(await fs.readFile(new URL("../../profiles/pi5.example.json",import.meta.url),"utf8"));
  assert.throws(()=>parseRecipe(machine));
  const m=parseRecipe({...machine,hardware_confirmed:true,build_width_mm:68,build_depth_mm:45,max_z_mm:74.0133});
  assert.deepEqual(m,{...defaults,w:68,d:45,travel:74.013});
  assert.ok(!("hardware_confirmed" in m)&&!("step_gpio" in m));
});
