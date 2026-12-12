import * as T from "three";
import {RoundedBoxGeometry} from "three/addons/geometries/RoundedBoxGeometry.js";
import {mergeGeometries} from "three/addons/utils/BufferGeometryUtils.js";

const pi=Math.PI, zAxis=new T.Vector3(0,0,1);
import spec from "../../mechanics/dimensions.json";
export const surface=spec.surface, screws=spec.adjusters;
export const upperContact=surface+spec.carriage_height+spec.origin_offset+spec.flag_size[2]/2+
  spec.roller_radius+spec.switch_lever_drop;
export const lowerContact=surface+spec.carriage_height-spec.usable_dip-spec.flag_size[2]/2-
  spec.roller_radius-spec.switch_lever_drop;
export const group=(parent,x=0,y=0,z=0)=>{
  const g=new T.Group();g.position.set(x,y,z);parent.add(g);return g;
};
const std=(color,metalness=.28,roughness=.48)=>new T.MeshStandardMaterial({color,metalness,roughness});
export const metal=std(0xcdd4dc,.74,.32);
const edge=std(0x76818e,.72,.37), bright=std(0xf6f9fe,.83,.22), dark=std(0x272e35,.56,.39);
const black=std(0x101318,.13,.66),warm=std(0xff6b23,.34,.34),alum=std(0xe1e5e8,.57,.45);
const white=std(0xfafaf8,.27,.33), bronze=std(0xd69747,.64,.33);
const green=std(0x216852,.24,.51),blue=std(0x3863a9,.39,.33),rust=std(0x9e2c1d,.28,.5);
const lit=new T.MeshBasicMaterial({color:0x77fcd8});
const vector=(x,y,z)=>new T.Vector3(x,y,z);
const axes={x:vector(1,0,0),y:vector(0,1,0),z:zAxis};
function part(g,geo,m,x,y,z){
  const o=new T.Mesh(geo,m);o.position.set(x,y,z);o.castShadow=true;o.receiveShadow=true;
  g.add(o);return o;
}
export function box(g,x,y,z,w,d,h,m,r=0){
  return part(g,r?new RoundedBoxGeometry(w,d,h,1,r):new T.BoxGeometry(w,d,h),m,x,y,z);
}
function cyl(g,x,y,z,r,l,m,axis="z",sides=24){
  const o=part(g,new T.CylinderGeometry(r,r,l,sides),m,x,y,z);
  o.quaternion.setFromUnitVectors(axes.y,axes[axis]);return o;
}
function pipe(g,points,r,m,segments=32){
  const path=new T.CatmullRomCurve3(points.map(p=>vector(...p)));
  return part(g,new T.TubeGeometry(path,segments,r,8,false),m,0,0,0);
}
function bolt(g,x,y,z,r=3,axis="z",sign=1){
  const d=axes[axis].clone().multiplyScalar(sign);
  cyl(g,x,y,z,r,1.8,edge,axis,14);
  cyl(g,x+d.x,y+d.y,z+d.z,r*.58,.5,black,axis,6);
}
function knob(g,x,y,z,r,h,m=warm,axis="z"){
  const k=group(g,x,y,z);k.quaternion.setFromUnitVectors(zAxis,axes[axis]);
  cyl(k,0,0,0,r,h,m);
  for(let j=0;j<20;j++){
    const a=j*pi/10;
    const body=box(k,r*Math.cos(a),r*Math.sin(a),0,r*.09,r*.11,h*.85,m);
    body.rotation.z=a;
  }
  cyl(k,0,0,h*.5,r*.48,1,dark);
  bolt(k,0,0,h*.5+1,r*.31);
  return k;
}

// Bake static parts in local space, keeping glass, dynamic lamps, text,
// lead screw, handwheel, moving carriage and platform separately addressable.
export function bake(g){
  g.updateWorldMatrix(true,true);
  const inv=g.matrixWorld.clone().invert(),sets=new Map();
  g.traverse(o=>{
    if(!o.isMesh||o.material.map||o.material.transparent||o.isInstancedMesh)return;
    if(!sets.has(o.material))sets.set(o.material,[]);
    sets.get(o.material).push(o);
  });
  for(const [m,list] of sets){
    if(list.length<2)continue;
    const pieces=list.map(o=>{
      const geom=o.geometry.index?o.geometry.toNonIndexed():o.geometry.clone();
      geom.deleteAttribute("uv");
      geom.applyMatrix4(inv.clone().multiply(o.matrixWorld));
      o.removeFromParent();o.geometry.dispose();
      return geom;
    });
    part(g,mergeGeometries(pieces,false),m,0,0,0);
    pieces.forEach(o=>o.dispose());
  }
}
function label(g,x,y,z,w,h,text,fg="#1a222c",bg=null){
  const canvas=document.createElement("canvas");
  canvas.width=512;canvas.height=Math.round(512*h/w);
  const ctx=canvas.getContext("2d");
  if(bg){ctx.fillStyle=bg;ctx.fillRect(0,0,512,canvas.height)}
  ctx.fillStyle=fg;ctx.textAlign="center";ctx.textBaseline="middle";
  ctx.font="bold "+Math.round(canvas.height*.74)+"px Arial";
  ctx.fillText(text,256,canvas.height*.53,496);
  const map=new T.CanvasTexture(canvas);map.colorSpace=T.SRGBColorSpace;map.anisotropy=4;
  const plane=part(g,new T.PlaneGeometry(w,h),new T.MeshBasicMaterial({
    map,transparent:true,depthWrite:false,polygonOffset:true,polygonOffsetFactor:-1
  }),x,y,z);plane.castShadow=false;plane.rotation.x=pi/2;
  return plane;
}

// Continuous recessed T-slots, black cap, bright edge lips. Cross section 40 × 40.
function profile(g,x,y,z,length,axis="z"){
  const p=group(g,x,y,z);p.quaternion.setFromUnitVectors(zAxis,axes[axis]);
  box(p,0,0,0,28,28,length,edge);
  for(let side=0;side<4;side++){
    const f=group(p);f.rotation.z=side*pi/2;
    box(f,0,-14.1,0,12,1,length-.4,dark);
    for(const k of [-1,1]){
      box(f,12*k,-17,0,15.5,6,length,metal,.6);
      box(f,6*k,-15.2,0,4,2.8,length-.2,edge);
      box(f,17*k,-12,0,6,3.8,length,metal);
      box(f,10*k,-19.94,0,.65,.22,length-.5,alum);
    }
  }
}
function slider(g,x,y,z,w,h,manual){
  if(![x,y,z,w,h].every(Number.isFinite)||typeof manual!=="boolean")throw Error("Invalid slide dimensions");
  const s=group(g,x,y,z);
  box(s,0,0,0,w,20,h-28,edge,2);
  box(s,0,-10,0,w-10,2,h-28,dark);
  for(const k of [-1,1]){
    box(s,k*w*.33,-14,0,11,8,h-12,bright,.9);
    box(s,k*w*.33,-18,0,6,.5,h-14,edge);
    for(let i=-3;i<=3;i++) bolt(s,k*w*.33,-18.5,i*h*.135,1.9,"y",-1);
    box(s,0,-8.5,k*(h/2-7),w+2,37,14,black,1.7);
    cyl(s,0,-17,k*(h/2-7),12,17,edge);
  }
  cyl(s,0,-17,0,manual?4:5.56,h+20,bright);
  if(manual)for(let j=-h/2+18;j<h/2-17;j+=5){
    const thread=cyl(s,0,-17,j,manual?4.4:6.2,1,edge,"z",12);thread.rotation.y=-.09;
  }
  if(manual){
    cyl(s,0,-17,h/2+20,6,36,dark);
    cyl(s,0,-17,h/2+36,30,9,black,"z",42);
    cyl(s,0,-17,h/2+41,24,2,edge);
    knob(s,0,-17,h/2+45,10,8);
    cyl(s,23,-17,h/2+53,5,23,dark);
    cyl(s,23,-17,h/2+65,5,3,warm);
  }else{
    const t=h/2;
    cyl(s,0,-17,t+13,11,24,bronze);
    for(let i=0;i<4;i++)cyl(s,0,-17,t+7+4*i,11.5,1.1,dark);
    for(const x of [-24,24]) box(s,x,-17,t+14,6,51,31,edge,1);
    box(s,0,-17,t+31,61,61,6,alum,1);
    box(s,0,-17,t+70,56,56,64,dark,5);
    for(const k of [-1,1]){
      box(s,0,-17,t+70+k*31,57,57,10,black,4);
      for(const l of [-1,1]){
        cyl(s,k*22,l*22-17,t+70,2.4,76,bright);
        bolt(s,k*22,l*22-17,t+109,3.6);
      }
    }
    cyl(s,0,-17,t+108,13,5,edge);
    cyl(s,0,-17,t+113,4,8,bright);
    box(s,0,-47,t+70,31,4,18,black,1);
    label(s,0,-49.3,t+70,28,8,"57   STEP","#dbe5ec");
  }
  return s;
}

function projector(g){
  const low=spec.focus_base_z-spec.focus_base[2]/2, y=spec.focus_center_y;
  const [w,h,depth]=spec.focus_back;
  box(g,0,y+(spec.focus_base[1]+depth)/2,low+h/2,w,depth,h,dark,1.6);
  // Two separate tilt plates. The cutouts leave the real optical axis open.
  for(const [blank,z,mat] of [[spec.focus_base,spec.focus_base_z,edge],
                               [spec.focus_carrier,spec.focus_carrier_z,metal]]){
    const [width,d,t]=blank, sketch=new T.Shape();
    sketch.moveTo(-width/2,y-d/2);sketch.lineTo(width/2,y-d/2);
    sketch.lineTo(width/2,y+d/2);sketch.lineTo(-width/2,y+d/2);sketch.closePath();
    const cut=new T.Path();cut.absarc(0,0,spec.focus_bore/2,0,2*pi,true);
    sketch.holes.push(cut);
    const geo=new T.ExtrudeGeometry(sketch,{depth:t-.6,bevelEnabled:true,bevelThickness:.3,
      bevelSize:.3,bevelSegments:1,curveSegments:32});
    part(g,geo,mat,0,0,z-t/2+.3);
  }
  for(const [x,y] of spec.focus_adjusters){
    cyl(g,x,y,low+6.5,2.5,13,bronze);
    knob(g,x,y,low-3,5,6).rotation.x=pi;
  }
  for(const [x,y] of spec.focus_return){
    cyl(g,x,y,low+5,2,18,bright);
    bolt(g,x,y,low-3,4,"z",-1);
  }
  box(g,0,14,445,92,119,83,alum,6);
  box(g,0,14,454,94,121,55,white,5);
  box(g,0,14,421,94,121,12,dark,3);
  box(g,0,14,413,82,106,5,edge,1);
  for(const k of [-1,1]){
    for(const x of [-35,35])bolt(g,x,14+47*k,487,3);
    for(let i=0;i<14;i++)box(g,47.03*k,-24+5*i,457,.8,2.6,29,dark,.38);
    for(let i=0;i<9;i++) box(g,47*k,-20+6*i,419,.8,3,5,black);
  }
  box(g,0,-46.6,453,64,1.1,26,alum,1);
  label(g,0,-47.3,458,52,14,"FurDLP");
  label(g,0,-47.5,445,41,6,"DLP  4710","#4b5361");
  box(g,-29,-47.3,422,14,1,2,lit);
  for(const [z,r,h,m] of [[405,34,9,dark],[399,27,6,bright],[389,26,15,black],
    [385,26.5,3,warm],[378,24,10,dark],[372,20,4,edge],[369,17,3,blue]]){
    cyl(g,0,0,z,r,h,m,"z",52);
  }
  for(let a=0;a<48;a++){
    const t=a*pi/24;
    cyl(g,26*Math.cos(t),26*Math.sin(t),392,.67,7,edge,"z",6);
  }
  for(const k of [-1,1]) knob(g,35*k,61,488,7,7);
  pipe(g,[[-35,65,446],[-63,88,465],[-81,118,386],[-48,144,306],[-39,150,145],[-106,95,71]],4,black,50);
  pipe(g,[[-33,72,454],[-50,96,483],[-60,117,386],[-33,135,283],[-27,136,75],[-94,74,65]],2.4,edge,43);
}

function limit(g,x,z,top){
  const s=group(g,x,-55,z);
  box(s,33,8.5,0,96,5,36,edge,2);
  box(s,61,23,0,28,24,36,dark,2);
  for(const k of [-1,1]){
    box(s,61,5.8,k*9,6.6,.4,13,black,1);
    bolt(s,61,5,k*9,4.8,"y",-1);
  }
  box(s,0,-1,0,26,14,15,black,1.5);
  for(const k of [-1,1])cyl(s,k*7,-9,0,2,2,bronze,"y");
  box(s,-7,0,top?-10:10,6,7,5,rust);
  const lever=box(s,-3,0,top?-12:12,34,4,1.7,bright);
  lever.rotation.y=top?-.25:.25;
  cyl(s,-19,0,top?-16:16,4,6,warm,"y");
}

function carrier(g){
  const f=spec.fixed_height,m=spec.moving_height;
  const [left,right]=spec.yoke_x,mid=(left+right)/2;
  box(g,spec.carriage_x,0,spec.carriage_height,...spec.carriage_size,dark,3);
  for(const side of [-1,1]){
    box(g,119,26*side,154,16,22,57,edge,2);
    for(let i=-1;i<=1;i++)bolt(g,89.7,26*side,154+25*i,3.1,"x",-1);
  }
  box(g,103,-49.5,154,...spec.flag_size,warm,1);
  // All adjusters stay above the rim even at the illustrative lower stop.
  for(const [z,mat] of [[f,metal],[m,edge]])
    box(g,mid,0,z,right-left,2*spec.yoke_half_y,spec.yoke_thickness,mat,1.5);
  for(const [x,y] of screws){
    cyl(g,x,y,f-1,2.5,23,bright);
    cyl(g,x,y,f+6.5,5,3,bronze,"z",6);
    knob(g,x,y,f+12,7,7);
    cyl(g,x,y,m+5,4,.6,bright);
  }
  for(const [x,y] of spec.preload){
    cyl(g,x,y,f-5,2,27,bright);
    for(let j=0;j<4;j++)cyl(g,x,y,f+5.5+j,4.8,.8,dark);
    bolt(g,x,y,f+10,4.6);
  }
  for(const [x,y] of spec.rod_centers){
    const height=m-spec.yoke_thickness/2+spec.plate[2];
    box(g,x,y,height/2-spec.plate[2],spec.rod_width,spec.rod_width,height,bright,1);
    bolt(g,x,y,m+5,3);
    bolt(g,x,y,-16,3,"z",-1);
  }
  box(g,0,0,-12,...spec.tray,dark,2);
  box(g,0,0,-4,...spec.plate,metal,2);
  box(g,0,0,.06,76,72,.15,edge);
  for(const [x,y] of spec.plate_mounts)bolt(g,x,y,-16,3.5,"z",-1);
}

function electronics(g){
  const p=group(g,-156,20,59);
  box(p,0,0,-9,64,106,6,edge,2);
  for(const x of [-23,23])for(const y of [-34,34]){
    cyl(p,x,y,-4,3,9,bronze,"z",6);
    bolt(p,x,y,2,2);
  }
  box(p,0,0,0,56,85,2.2,green,2);
  box(p,0,9,4,33,35,5,edge,1.2);
  for(let x=-14;x<=14;x+=3)box(p,x,9,9,1.2,35,8,alum);
  for(const x of [-17,1,18]){
    box(p,x,-36,9,15,16,17,bright,1.5);
    box(p,x,-44.1,9,12,1,12,black);
    if(x!==18)box(p,x,-44.5,9,10,1,4,blue);
  }
  for(let j=0;j<20;j++) for(const x of [-24,-21])cyl(p,x,-13+j*2.54,5,.69,10,bronze,"z",6);
  for(const y of [-6,12,28])box(p,27,y,4,7,9,6,bright,.6);
  const driver=group(g,-147,111,76);
  box(driver,0,0,0,68,74,54,black,3);
  for(let i=-4;i<=4;i++)box(driver,7*i,0,28,3,70,8,dark);
  box(driver,0,-42,-9,57,12,20,green,1);
  for(let i=0;i<7;i++)bolt(driver,-24+8*i,-48,-9,2,"y",-1);
  label(driver,0,-37.2,12,47,11,"TB6600","#f1f6f8");
  const screen=group(g,-143,-104,100);
  box(g,-145,-90,66,30,28,53,dark,3);
  screen.rotation.x=-.44;
  box(screen,0,0,0,107,16,72,black,5);
  box(screen,0,-8,0,94,1,57,dark,2);
  label(screen,-22,-8.8,16,36,10,"FurDLP","#fbfaf6");
  label(screen,24,-8.8,16,29,6,"PI   05","#86e5c3");
  for(let i=0;i<4;i++)box(screen,-24,-9,-1-4*i,34-3*i,.5,1.2,edge);
  box(screen,25,-8.7,-4,23,1,16,blue);
  box(screen,25,-9.5,-4,10,1,6,dark);
  box(screen,0,-9,-20,82,1,3,edge);
  box(screen,-16,-9.7,-20,50,1,3,warm);
  for(const x of [-49,49])for(const z of [-30,30])bolt(screen,x,-7.9,z,2.3,"y",-1);
  pipe(g,[[-143,-105,87],[-166,-80,64],[-143,-40,55],[-149,-22,63]],2.7,black);
  pipe(g,[[-149,50,65],[-119,52,71],[-128,68,63],[-143,67,68]],1.7,warm);
  pipe(g,[[-139,70,64],[-97,122,51],[84,140,56],[180,105,56],[190,48,244],[171,16,434],[151,9,446]],3.2,black,60);
}
function tank(g){
  box(g,0,0,48,178,152,10,dark,4);
  box(g,0,0,55,163,138,6,edge,2);
  for(const s of [-1,1]){
    for(const t of [-1,1]){
      box(g,s*79,t*67,127,5,5,142,metal,1);
      bolt(g,s*79,t*67,199,3);
      box(g,s*80,t*68,62,9,9,13,dark,1);
    }
    for(const z of [59,196]){
      box(g,0,68*s,z,168,5,z===196?7:5,metal,1);
      box(g,81*s,0,z,5,135,z===196?7:5,alum,1);
    }
  }
  for(let i=0;i<=10;i++){
    box(g,-62,-68.5,75+i*10,i%5?5:12,1,.85,alum);
  }
  const glass=new T.MeshPhysicalMaterial({color:0x91d6e4,roughness:.14,transparent:true,opacity:.12,
    metalness:.1,depthWrite:false,side:T.FrontSide});
  const resin=new T.MeshPhysicalMaterial({color:0x30aabc,roughness:.24,transparent:true,opacity:.19,
    metalness:.23,depthWrite:false});
  const top=new T.MeshPhysicalMaterial({color:0x5ac9d7,roughness:.17,transparent:true,opacity:.20,
    metalness:.5,depthWrite:false});
  for(const [geo,m,order] of [[new T.BoxGeometry(160,136,138),glass,4],
    [new T.BoxGeometry(153,129,surface-58),resin,2]]){
    const o=part(g,geo,m,0,0,order===4?128:(58+surface)/2);
    o.castShadow=false;o.renderOrder=order;
  }
  const skin=part(g,new T.PlaneGeometry(154,130),top,0,0,surface);
  skin.castShadow=false;skin.renderOrder=3;
}

function lightPyramid(group){
  const v=[],uv=[];
  for(let k=0;k<4;k++){
    const corners=[[-1,-1],[1,-1],[1,1],[-1,1]],a=corners[k],b=corners[(k+1)%4];
    const start=[.16*a[0],.16*a[1],1],end=[.16*b[0],.16*b[1],1];
    v.push(...a,0,...b,0,...end,...a,0,...end,...start);
    uv.push(0,0,1,0,1,1,0,0,1,1,0,1);
  }
  const geometry=new T.BufferGeometry();
  geometry.setAttribute("position",new T.Float32BufferAttribute(v,3));
  geometry.setAttribute("uv",new T.Float32BufferAttribute(uv,2));
  const material=new T.ShaderMaterial({
    vertexShader:"varying vec2 coord;void main(){coord=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0);}",
    fragmentShader:"varying vec2 coord;void main(){float edge=pow(abs(coord.x*2.-1.),10.);float hot=pow(coord.y,4.);float a=.11+.18*edge+.36*hot+.15*pow(1.-coord.y,7.); gl_FragColor=vec4(.10,.39+hot*.34,1.,a);}",
    depthWrite:false,transparent:true,blending:T.AdditiveBlending,side:T.DoubleSide
  });
  const prism=part(group,geometry,material,0,0,surface+.5);
  prism.castShadow=false;prism.renderOrder=6;
  return prism;
}

// Visual lead is only a nominal 4 mm. Driver calibration never uses this value.
class Lead extends T.Curve{
  getPoint(f,p=new T.Vector3()){
    const z=(f-.5)*284,a=z*Math.PI/2;
    return p.set(5.78*Math.cos(a),5.78*Math.sin(a),z);
  }
}

export function machine(scene){
  const root=group(scene), body=group(root);
  for(const k of [-1,1]){
    profile(body,0,k*155,20,400,"x");
    profile(body,180*k,0,20,270,"y");
    profile(body,k*63,0,20,270,"y");
    for(const s of [-1,1]){
      cyl(body,k*176,s*155,-6,16,12,black);
      box(body,k*200.7,s*155,20,2,39,39,dark,1);
      bolt(body,201.6*k,155*s,20,4,"x",k);
      box(body,k*177,s*155,41,40,33,3,edge,1);
      for(const x of [-11,11])bolt(body,k*177+x,s*155,43,3.3);
    }
  }
  profile(body,0,153,282,484);
  profile(body,180,0,222,364);
  box(body,0,153,525,40,40,3,black);
  box(body,180,0,406,40,40,4,black);
  for(const k of [-1,1]){
    box(body,180,k*31,72,37,19,64,edge,3);
    box(body,32*k,153,70,24,38,60,metal,2);
    for(const z of [56,85]){
      bolt(body,199,k*31,z,4,"x");
      bolt(body,32*k,133,z,4,"y",-1);
    }
  }
  // Front panel identifier and bezel
  box(body,0,-175.4,20,123,3,29,dark,2);
  label(body,-14,-177,20,76,17,"FurDLP","#ecf1f5");
  label(body,39,-177.2,20,25,16,"05","#ff7c38");
  slider(body,0,120,403,72,222,true);
  slider(body,spec.slide_back_x,0,spec.slide_z,80,318,false).rotation.z=-pi/2;
  limit(body,spec.switch_x,upperContact,true);limit(body,spec.switch_x,lowerContact,false);
  const optics=group(root);
  projector(optics);bake(optics);
  electronics(body);
  tank(body);
  bake(body);
  const carriage=group(root,0,0,surface);
  carrier(carriage);bake(carriage);
  const light=group(root),beam=lightPyramid(light);
  const spot=new T.PointLight(0x387cff,18000,212,1.9);spot.position.set(0,0,235);light.add(spot);
  const source=new T.PointLight(0x729fff,3300,62,1.9);source.position.set(0,0,358);light.add(source);
  const glow=part(light,new T.CircleGeometry(16,36),new T.MeshBasicMaterial({
    color:0xd5eeff,side:T.DoubleSide}),0,0,366.6);glow.castShadow=false;
  light.visible=false;
  const screw=part(root,new T.TubeGeometry(new Lead(),71*22,.52,6,false),edge,
    spec.slide_back_x-17,0,spec.slide_z);
  return {root,carriage,light,beam,screw,optics,body};
}
