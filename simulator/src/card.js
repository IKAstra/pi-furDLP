// All dimensions are mm, mm/min and seconds outside this codec.
// No motor, GPIO or LED current commands ever come from a card.
export const W=1920, H=1080, PIXELS=W*H;
export const defaults = {
  w:50, d:50, travel:200, h:.1, bottom:8, first:5, normal:6,
  dip:5, down:65, up:150, pre:3, post:1, aa:1, mx:false, my:false,
  scale:100, rx:0, ry:0, rz:0,
};
const words=["n","w","d","h","bottom","first","normal","dip","down","up","pre","post"];
const table=Uint32Array.from({length:256},(_,n)=>{
  for(let k=0;k<8;k++) n=(n>>>1)^((n&1)?0xEDB88320:0);
  return n>>>0;
});

export function crc(bytes, initial=0) {
  let value=initial^(-1);
  for(let i=0;i<bytes.length;i++) value=table[(value^bytes[i])&255]^(value>>>8);
  return (value^(-1))>>>0;
}

export function encode(frame){
  if(frame.length!==PIXELS) throw Error("图像尺寸不符");
  const buffer=new Uint8Array(PIXELS);
  let pos=0;
  for(let i=0;i<PIXELS;){
    const start=i, val=frame[i++], end=Math.min(PIXELS,start+65535);
    while(i<end && frame[i]===val) i++;
    if(pos+3>=PIXELS) return frame;
    buffer[pos++]=i-start;
    buffer[pos++]=(i-start)>>>8;
    buffer[pos++]=val;
  }
  return buffer.slice(0,pos);
}

export function decode(bytes) {
  if(bytes.length===PIXELS) return bytes;
  if(bytes.length>PIXELS || bytes.length%3) throw Error("层编码长度异常");
  const frame=new Uint8Array(PIXELS);
  let pos=0;
  for(let j=0;j<bytes.length;j+=3){
    const count=bytes[j]|(bytes[j+1]<<8);
    if(!count || pos+count>PIXELS) throw Error("游程长度异常");
    frame.fill(bytes[j+2],pos,pos+count);
    pos+=count;
  }
  if(pos!==PIXELS) throw Error("层数据不完整");
  return frame;
}

const valid=(v,lo,hi)=>Number.isInteger(v)&&v>=lo&&v<=hi;
export function check(c){
  const values=words.map((k,i)=>{
    const x=c[k]*(i===0||i===4?1:1000), v=Math.round(x);
    if(!Number.isFinite(x)||Math.abs(x-v)>1e-5) throw Error("数值需精确到整微米、毫秒和层");
    return v;
  });
  const [n,w,d,h,b,first,normal,dip,down,up,pre,post]=values;
  if(!valid(n,1,100000)||!valid(h,1,5000)) throw Error("层高范围 0.001–5 mm，最多 10 万层");
  if(!valid(w,1,1e6)||!valid(d,1,1e6)) throw Error("请输入有效成像宽度与深度");
  if(!valid(b,0,1e5)||!valid(first,1,60000)||!valid(normal,1,60000)) throw Error("检查底层数及曝光时间，单次上限 60 秒");
  if(!valid(pre,0,6e5)||!valid(post,0,6e5)) throw Error("静置时间需在 0–600 秒");
  if(!valid(dip,0,5e4)||n*h+dip>1e6||!valid(down,1,1e6)||!valid(up,1,1e6))
    throw Error("下沉量、速度或总行程越界");
  if(!Number.isFinite(c.travel)||n*h+dip>c.travel*1000+1e-6) throw Error("末层高度加下沉余量超过 Z 可用行程");
  values[4]=Math.min(n,b);
  return values;
}
function u32(a){return new DataView(a.buffer,a.byteOffset,a.byteLength)}
const magic=new TextEncoder().encode("FURCARD3");

export class Writer{
  constructor(c){
    this.config=check(c);
    this.hash=0; this.size=64; this.index=0;
    this.frames=[]; this.chunks=[];
  }
  add(frame){
    const bytes=encode(frame);
    const meta=new Uint8Array(16), view=u32(meta);
    [++this.index, bytes.length, crc(bytes), crc(frame)].forEach((v,i)=>view.setUint32(i*4,v,true));
    this.hash=crc(meta,this.hash);
    this.size+=16+bytes.length;
    if(this.size>4294967295) throw Error("任务超过 FAT32 单文件上限");
    this.frames.push(meta,bytes);
    if(this.frames.length>=64 || bytes.length===PIXELS){
      this.chunks.push(new Blob(this.frames)); this.frames=[];
    }
  }
  finish(){
    if(this.index!==this.config[0]) throw Error("缺少层数据");
    const head=new Uint8Array(64), view=u32(head);
    head.set(magic);
    [...this.config,this.hash].forEach((v,i)=>view.setUint32(8+i*4,v,true));
    view.setUint32(60,crc(head.subarray(0,60)),true);
    return new Blob([head,...this.chunks,...this.frames],{type:"application/octet-stream"});
  }
}

export async function readCard(file, accept=()=>{}){
  if(file.size<64||file.size>4294967295) throw Error("FDP 文件大小异常");
  let start=-1, buf;
  async function range(pos,n){
    if(pos+n>file.size) throw Error("FDP 数据被截断");
    if(start<0||pos<start||pos+n>start+buf.length){
      start=pos;
      buf=new Uint8Array(await file.slice(pos,pos+Math.max(8<<20,n)).arrayBuffer());
    }
    return buf.subarray(pos-start,pos-start+n);
  }
  const head=await range(0,64), dv=u32(head);
  if(!magic.every((v,i)=>head[i]===v)||crc(head.subarray(0,60))!==dv.getUint32(60,true))
    throw Error("FDP 文件头校验失败");
  const cfg={...defaults, travel:1000};
  words.forEach((k,i)=>cfg[k]=dv.getUint32(8+i*4,true)/(i===0||i===4?1:1000));
  check(cfg);
  if(cfg.bottom>cfg.n) throw Error("底层数超过总层数");
  const entries=[];
  let offset=64, digest=0;
  for(let i=1;i<=cfg.n;i++){
    const meta=await range(offset,16), view=u32(meta);
    const len=view.getUint32(4,true);
    if(view.getUint32(0,true)!==i||!len||len>PIXELS) throw Error("层号或长度异常");
    digest=crc(meta,digest);
    offset+=16;
    const bytes=await range(offset,len);
    const raw=decode(bytes);
    if(crc(bytes)!==view.getUint32(8,true)||crc(raw)!==view.getUint32(12,true))
      throw Error("第 "+i+" 层校验失败");
    entries.push([offset,len]);
    accept(raw,i,cfg);
    offset+=len;
  }
  if(offset!==file.size||digest!==dv.getUint32(56,true)) throw Error("FDP 目录校验失败");
  return {cfg,async frame(i){
    if(!valid(i,1,cfg.n)) throw Error("层号越界");
    const [offset,len]=entries[i-1];
    return decode(await range(offset,len)).slice();
  }};
}
