import {STLLoader} from "three/addons/loaders/STLLoader.js";
import {OBJLoader} from "three/addons/loaders/OBJLoader.js";
import {STLExporter} from "three/addons/exporters/STLExporter.js";
import {BufferGeometry, BufferAttribute, Mesh} from "three";
import {impeller, solid, place, Sections} from "./mesh.js";
import {W,H,defaults,Writer,readCard} from "./card.js";

// Reduced surface from a verified FDP for display only. All inspection
// and export use full-size masks. No inferred surface feeds printing.
class Volume {
  constructor(c){
    this.x=128;this.y=96;this.z=Math.min(80,c.n);
    this.w=c.w;this.d=c.d;this.n=c.n;this.height=c.n*c.h;
    this.grid=new Uint8Array(this.x*this.y*this.z);
    this.next=0;
  }
  add(img,i){
    const {x,y,z,n}=this,k=this.next;
    if(k>=z||i!==1+Math.floor((k+.5)*n/z))return;
    for(let b=0;b<y;b++)for(let a=0;a<x;a++){
      const src=Math.floor((y-b-.5)*H/y)*W+Math.floor((a+.5)*W/x);
      this.grid[(k*y+b)*x+a]=img[src]>0;
    }
    this.next++;
  }
  mesh(){
    const {x:X,y:Y,z:Z}=this, at=(x,y,z)=>x>=0&&x<X&&y>=0&&y<Y&&z>=0&&z<Z&&this.grid[(z*Y+y)*X+x];
    const p=[], idx=[], scale=[this.w/X,this.d/Y,this.height/Z], origin=[-this.w/2,-this.d/2,0];
    for(let z=0;z<Z;z++)for(let y=0;y<Y;y++)for(let x=0;x<X;x++){
      if(!at(x,y,z))continue;
      const v=[x,y,z];
      for(let d=0;d<3;d++) for(const s of [-1,1]){
        const next=v.slice();next[d]+=s;
        if(at(...next))continue;
        if(idx.length>1200000) return {p:new Float32Array(),idx:new Uint32Array()};
        const u=(d+1)%3,w=(d+2)%3,m=p.length/3;
        for(const [du,dw] of [[0,0],[1,0],[1,1],[0,1]]){
          const pt=v.slice();pt[d]+=s===1?1:0;pt[u]+=du;pt[w]+=dw;
          for(let a=0;a<3;a++) p.push(pt[a]*scale[a]+origin[a]);
        }
        if(s===1) idx.push(m,m+1,m+2,m,m+2,m+3);
        else idx.push(m,m+2,m+1,m,m+3,m+2);
      }
    }
    return {p:new Float32Array(p),idx:new Uint32Array(idx)};
  }
}

let raw=null, model=null, slicer=null, card=null, name="", pending=0;
async function geometry(file){
  if(!file) return impeller();
  if(file.size>64*1024*1024) throw Error("文件较大，请使用 Python 切片器");
  if(/\.stl$/i.test(file.name)){
    const buffer=await file.arrayBuffer();
    if(buffer.byteLength>=84 && new DataView(buffer).getUint32(80,true)>600000 &&
       !new TextDecoder().decode(buffer.slice(0,80)).trim().toLowerCase().startsWith("solid"))
      throw Error("STL 文件头异常或面数超过 60 万");
    return new STLLoader().parse(buffer).getAttribute("position").array;
  }
  if(!/\.obj$/i.test(file.name)) throw Error("请选择 STL、OBJ 或 FDP");
  const obj=new OBJLoader().parse(await file.text());
  const parts=[];
  obj.traverse(x=>{if(x.isMesh)parts.push(x.geometry.attributes.position.array)});
  const dest=new Float32Array(parts.reduce((s,a)=>s+a.length,0));
  let pos=0;
  for(const part of parts){dest.set(part,pos);pos+=part.length}
  return dest;
}

function sendShape(token, points, idx, extra){
  postMessage({type:"shape",token,name,points,idx,...extra},[points.buffer,idx.buffer]);
}

async function perform(msg){
  const {type,token,file,settings,index}=msg;
  if(type==="model"||type==="place"){
    const mesh=type==="model"?solid(await geometry(file)):raw;
    const result=place(mesh,settings||defaults);
    const sections=result.warning?null:new Sections(result);
    raw=mesh;card=null;model=result;slicer=sections;
    if(type==="model") name=file?.name||"Helix.stl";
    sendShape(token,new Float32Array(result.v),result.ids.slice(),{
      dims:result.dims,cfg:result.c,volume:result.volume,warning:result.warning,card:false
    });
  }else if(type==="card"){
    let volume;
    const loaded=await readCard(file,(bytes,i,c)=>{
      if(!volume) volume=new Volume(c);
      volume.add(bytes,i);
      if(i%8===0)postMessage({type:"progress",i,n:c.n,token});
    });
    const {p,idx}=volume.mesh();
    card=loaded;raw=model=slicer=null;name=file.name;
    const cfg=card.cfg;
    sendShape(token,p,idx,{card:true,dims:[cfg.w,cfg.d,cfg.h*cfg.n],cfg,volume:null,warning:""});
  }else if(type==="frame"){
    const prior=index===1?null:card?await card.frame(index-1):slicer.frame(index-1);
    const mask=card?await card.frame(index):slicer.frame(index);
    let sum=0;
    for(let i=0;i<mask.length;i++) sum+=mask[i];
    postMessage({type:"frame",token,index,mask,prior,ratio:sum/(255*mask.length)},prior?[mask.buffer,prior.buffer]:[mask.buffer]);
  }else if(type==="export"){
    if(!slicer) throw Error("当前任务无法重新切片");
    const writer=new Writer(model.c);
    for(let i=1;i<=model.c.n;i++){
      writer.add(slicer.frame(i));
      if(i%4===0||i===model.c.n){
        postMessage({type:"progress",i,n:model.c.n,token});
        // Allow cancellation messages without abandoning the selected mesh.
        await new Promise(res=>setTimeout(res,0));
        if(token!==pending)return;
      }
    }
    const blob=writer.finish();
    await readCard(blob);
    if(pending===token)postMessage({type:"exported",token,blob,ext:"FDP"});
  }else if(type==="stl"){
    const geom=new BufferGeometry();
    geom.setAttribute("position",new BufferAttribute(new Float32Array(model.v),3));
    geom.setIndex(new BufferAttribute(model.ids,1));
    const bytes=new STLExporter().parse(new Mesh(geom),{binary:true});
    postMessage({type:"exported",token,blob:new Blob([bytes]),ext:"stl"});
  }
}

let last=Promise.resolve();
onmessage=({data})=>{
  if(data.type!=="frame") pending=data.token;
  if(data.type==="cancel")return;
  last=last.then(()=>perform(data)).catch(err=>postMessage({
    type:"error",token:data.token,message:err.message||String(err),op:data.type
  }));
};
