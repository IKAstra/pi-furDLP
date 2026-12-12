// Vertices in model coordinates (X right, Y away, Z up), millimetres.
// One procedural, closed shell. The same triangles drive the two 3D views,
// the layer masks, the exported STL and the standalone print job.
import { W, H, PIXELS, check } from "./card.js";

export function impeller(){
  const faces=[], rings=[];
  const N=240, sections=36, height=14.4, tau=2*Math.PI;
  const quad=(a,b,c,d)=>faces.push(...a,...b,...c,...a,...c,...d);
  for(let j=0;j<=sections;j++){
    const t=j/sections, z=t*height;
    const rim=Math.min(1,j/2,(sections-j)/2);
    const outer=[], inner=[];
    for(let i=0;i<N;i++){
      const a=i*tau/N, tooth=10*a-8*t;
      const r=12.6+5.6*(.5+.5*Math.cos(tooth))**1.6 +.55*Math.sin(Math.PI*t) - .65*(1-rim);
      const d=5.7+.55*(1-rim);
      outer.push([r*Math.cos(a),r*Math.sin(a),z]);
      inner.push([d*Math.cos(a),d*Math.sin(a),z]);
    }
    rings.push({outer,inner});
    const prev=rings[j-1];
    for(let i=0;i<N;i++){
      const k=(i+1)%N;
      if(j){
        quad(prev.outer[i],prev.outer[k],outer[k],outer[i]);
        quad(prev.inner[k],prev.inner[i],inner[i],inner[k]);
      }
      if(!j) quad(outer[i],inner[i],inner[k],outer[k]);
      if(j===sections) quad(outer[i],outer[k],inner[k],inner[i]);
    }
  }
  return new Float32Array(faces);
}

export function solid(xyz){
  if(!xyz.length||xyz.length%9) throw Error("请导入含三角面的 STL 或 OBJ");
  if(xyz.length>9*600000) throw Error("超过 60 万面，请先简化或使用 Python 切片器");
  const pool=new Map(), edges=new Map(), coords=[], ids=new Uint32Array(xyz.length/3);
  let volume=0;
  const base=xyz.length/3+1;
  for(let i=0;i<xyz.length;i+=3){
    const x=xyz[i],y=xyz[i+1],z=xyz[i+2];
    if(!Number.isFinite(x+y+z)) throw Error("模型含异常坐标");
    const key=Math.round(x*1e7)+","+Math.round(y*1e7)+","+Math.round(z*1e7);
    let id=pool.get(key);
    if(id===undefined){id=coords.length/3;pool.set(key,id);coords.push(x,y,z)}
    ids[i/3]=id;
    if(i%9!==6) continue;
    const face=i/3-2;
    for(let k=0;k<3;k++){
      const a=ids[face+k],b=ids[face+((k+1)%3)];
      const code=Math.min(a,b)*base+Math.max(a,b);
      const dir=a<b?1:-1;
      if(a===b) throw Error("存在退化面，请修复模型");
      if(!edges.has(code)) edges.set(code,dir);
      else if(edges.get(code)!==-dir) throw Error("网格存在非流形边或法线方向不一致");
      else edges.set(code,0);
    }
    const ax=xyz[i-6]-xyz[0],ay=xyz[i-5]-xyz[1],az=xyz[i-4]-xyz[2];
    const bx=xyz[i-3]-xyz[i-6],by=xyz[i-2]-xyz[i-5],bz=xyz[i-1]-xyz[i-4];
    const cx=x-xyz[i-6],cy=y-xyz[i-5],cz=z-xyz[i-4];
    const nx=by*cz-bz*cy,ny=bz*cx-bx*cz,nz=bx*cy-by*cx;
    if(nx*nx+ny*ny+nz*nz<4e-28) throw Error("存在零面积三角面");
    volume+=ax*nx+ay*ny+az*nz;
  }
  for(const val of edges.values()) if(val) throw Error("模型有开口，请先修复边界");
  if(!(volume>6e-12)) throw Error("请检查法线方向和模型体积");
  return {coords:new Float64Array(coords),ids,volume:volume/6};
}

export function place(mesh,cfg){
  if(!(cfg.scale>0)||![cfg.rx,cfg.ry,cfg.rz,cfg.scale].every(Number.isFinite)) throw Error("请检查旋转与缩放");
  const rad=Math.PI/180;
  const [A,B,C]=[cfg.rx,cfg.ry,cfg.rz].map(r=>r*rad);
  const sin=Math.sin,cos=Math.cos;
  const v=new Float64Array(mesh.coords.length), lo=[Infinity,Infinity,Infinity],hi=lo.map(x=>-x);
  for(let i=0;i<v.length;i+=3){
    const x=mesh.coords[i],y=mesh.coords[i+1],z=mesh.coords[i+2];
    const y1=y*cos(A)-z*sin(A),z1=y*sin(A)+z*cos(A);
    const x1=x*cos(B)+z1*sin(B),z2=-x*sin(B)+z1*cos(B);
    v[i]=x1*cos(C)-y1*sin(C);v[i+1]=x1*sin(C)+y1*cos(C);v[i+2]=z2;
    for(let k=0;k<3;k++){
      v[i+k]*=cfg.scale/100;
      lo[k]=Math.min(lo[k],v[i+k]);hi[k]=Math.max(hi[k],v[i+k]);
    }
  }
  const dims=lo.map((x,i)=>hi[i]-x);
  if(dims.some(x=>x<1e-7 || !Number.isFinite(x))) throw Error("模型几何尺寸异常");
  for(let i=0;i<v.length;i++) v[i]-=lo[i%3]+(i%3===2?0:dims[i%3]/2);
  const n=Math.max(1,Math.ceil((dims[2]-Math.max(1e-7,dims[2]*1e-7))/cfg.h));
  const c={...cfg,n};
  let warning="";
  try{
    check(c);
    if(dims[0]>c.w+1e-7||dims[1]>c.d+1e-7) throw Error("模型超过成像范围，点击「适配」或调整缩放");
    if(![1,2,4].includes(c.aa)) throw Error("不支持该抗锯齿倍率");
  }catch(err){warning=err.message}
  return {v,ids:mesh.ids,dims,c,warning,volume:mesh.volume*(cfg.scale/100)**3};
}

// Reject a crossing instead of silently turning overlapping shells into a void.
function validateContours(segments){
  const det=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
  segments.sort((a,b)=>a.minY-b.minY);
  const alive=new Set(), degree=new Map();
  for(const s of segments){
    const {a,b}=s;
    if(a[0]===b[0]&&a[1]===b[1]) throw Error("存在退化截面，请微调层高或修复模型");
    for(const p of [a,b]) degree.set(p,(degree.get(p)||0)+1);
    for(const prev of alive){
      if(prev.maxY<s.minY){alive.delete(prev);continue}
      if(s.minX>prev.maxX || s.maxX<prev.minX) continue;
      const c=prev.a, d=prev.b;
      if(a===c||a===d||b===c||b===d){
        const common=a===c||a===d?a:b, v=common===a?b:a,w=common===c?d:c;
        if(det(common,v,w)===0&&(v[0]-common[0])*(w[0]-common[0])+(v[1]-common[1])*(w[1]-common[1])>0)
          throw Error("截面轮廓重叠，请先布尔合并");
        continue;
      }
      if(det(a,b,c)*det(a,b,d)<=0 && det(c,d,a)*det(c,d,b)<=0)
        throw Error("截面出现自交或接触，请先修复网格");
    }
    alive.add(s);
  }
  for(const count of degree.values()) if(count!==2) throw Error("截面未闭合");
}

export class Sections{
  constructor(model){
    if(model.warning) throw Error(model.warning);
    this.model=model;
    const {v,ids}=model, count=ids.length/3;
    const min=this.min=new Float64Array(count), max=this.max=new Float64Array(count);
    const heights=[];
    for(let i=2;i<v.length;i+=3) heights.push(v[i]);
    this.zs=Float64Array.from(new Set(heights)).sort();
    for(let i=0;i<count;i++){
      const a=v[3*ids[3*i]+2],b=v[3*ids[3*i+1]+2],c=v[3*ids[3*i+2]+2];
      min[i]=Math.min(a,b,c); max[i]=Math.max(a,b,c);
    }
    this.start=Uint32Array.from({length:count},(_,i)=>i).sort((a,b)=>min[a]-min[b]);
    this.end=this.start.slice().sort((a,b)=>max[a]-max[b]);
    this.reset();
  }
  reset(){this.active=new Set();this.i=0;this.j=0;this.z=-Infinity}
  contour(index){
    const {c,v,dims,ids}=this.model;
    if(!Number.isInteger(index)||index<1||index>c.n) throw Error("层号越界");
    const low=(index-1)*c.h, high=Math.min(index*c.h,dims[2]);
    let z=(low+high)/2;
    let l=0,r=this.zs.length;
    while(l<r){
      const k=(l+r)>>1;
      if(this.zs[k]<z-1e-7) l=k+1;else r=k;
    }
    if(l<this.zs.length&&Math.abs(this.zs[l]-z)<1e-7) z+=Math.min((high-low)*1e-4,1e-5);
    if(z<this.z) this.reset();
    this.z=z;
    while(this.i<this.start.length&&this.min[this.start[this.i]]<=z) this.active.add(this.start[this.i++]);
    while(this.j<this.end.length&&this.max[this.end[this.j]]<=z) this.active.delete(this.end[this.j++]);
    const pts=new Map(), edges=[],base=v.length/3+1,round=x=>Math.round(x*1e8)/1e8;
    for(const t of this.active){
      const line=[];
      for(let k=0;k<3;k++){
        const a=ids[3*t+k],b=ids[3*t+(k+1)%3];
        const za=v[3*a+2],zb=v[3*b+2];
        if((za>z)===(zb>z))continue;
        const code=Math.min(a,b)*base+Math.max(a,b);
        let q=pts.get(code);
        if(!q){
          const u=(z-za)/(zb-za);
          q=[0,1].map(j=>round(v[3*a+j]+u*(v[3*b+j]-v[3*a+j])));
          pts.set(code,q);
        }
        line.push(q);
      }
      if(line.length!==2) throw Error("切面相交数量异常");
      const [a,b]=line;
      edges.push({a,b,minX:Math.min(a[0],b[0]),maxX:Math.max(a[0],b[0]),
        minY:Math.min(a[1],b[1]),maxY:Math.max(a[1],b[1])});
    }
    validateContours(edges);
    return edges;
  }
  frame(index){
    try{return raster(this.contour(index),this.model.c)}
    catch(e){throw Error("第 "+index+" 层 · "+e.message)}
  }
}

// Scanline pixel centres. Use open intervals on both sides. At horizontal
// edges, explicitly clear the entire boundary including the endpoints.
export function raster(edges,c){
  const f=c.aa, w=W*f,h=H*f, rows=[], onRow=[];
  const toX=x=>(x+c.w/2)*w/c.w-.5, toY=y=>(c.d/2-y)*h/c.d-.5;
  const snap=v=>Math.abs(v-Math.round(v))<1e-8?Math.round(v):v;
  let count=0;
  for(const {a,b,minX,maxX} of edges){
    const x0=toX(a[0]),x1=toX(b[0]),y0=snap(toY(a[1])),y1=snap(toY(b[1]));
    if(Number.isInteger(y0)&&y0>=0&&y0<h){
      const l=y0===y1?toX(minX):x0,r=y0===y1?toX(maxX):x0;
      (onRow[y0]??=[]).push([Math.ceil(snap(l)),Math.floor(snap(r))+1]);
    }
    const end=Math.min(h,Math.ceil(Math.max(y0,y1)));
    for(let y=Math.max(0,Math.ceil(Math.min(y0,y1)));y<end;y++){
      if(++count>4e6) throw Error("单层交点过多，请先简化网格");
      (rows[y]??=[]).push(snap(x0+(x1-x0)*(y-y0)/(y1-y0)));
    }
  }
  const out=new Uint8Array(PIXELS), row=new Uint8Array(w), sum=new Uint16Array(W);
  for(let y=0;y<h;y++){
    const data=rows[y], outY=Math.floor(y/f), dest=(c.my?H-1-outY:outY)*W;
    if(data){
      if(data.length%2) throw Error("截面扫描线未配对");
      data.sort((a,b)=>a-b);
      row.fill(0);
      for(let j=0;j<data.length;j+=2){
        const a=Math.max(0,Math.floor(data[j])+1), b=Math.min(w,Math.ceil(data[j+1]));
        if(b>a) row.fill(255,a,b);
      }
      if(onRow[y]) for(const [l,r] of onRow[y]) if(r>l) row.fill(0,Math.max(0,l),Math.max(0,r));
      if(f===1) out.set(c.mx?row.reverse():row,dest);
      else for(let i=0;i<W;i++){
        let v=0;
        for(let k=0;k<f;k++) v+=row[i*f+k];
        sum[i]+=Math.round(v/f);
      }
    }
    if(f>1&&y%f===f-1){
      for(let i=0;i<W;i++) out[dest+(c.mx?W-1-i:i)]=Math.round(sum[i]/f);
      sum.fill(0);
    }
  }
  return out;
}
