export const phases=["下沉","回位","流平","稳帧","曝光","暗置"];
export const homeSteps=["寻原点","退让","慢速复探","抵达液面"];
export const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
export function clock(sec){
  const t=Math.max(0,Math.floor(sec));
  return [Math.floor(t/3600),Math.floor(t/60)%60,t%60].map(i=>String(i).padStart(2,"0")).join(":");
}

function stroke(start,end,speed,a){
  const d=Math.abs(end-start), r=Math.min(speed/60/a,Math.sqrt(d/a)), v=a*r;
  const duration=d?r+d/v:0;
  return {duration,pos(t){
    if(t<=0)return start;
    if(t>=duration)return end;
    const x=t<r?a*t*t/2:t<duration-r?v*(t-r/2):d-a*(duration-t)**2/2;
    return start+Math.sign(end-start)*x;
  }};
}

// The workstation shows the continuous acceleration envelope. GPIO rounding,
// acceleration at individual steps and controller latency stay machine-side.
export class Cycle {
  constructor(c,a=5,video=.1){
    this.c=c;
    this.down=stroke(0,c.h+c.dip,c.down,a);
    this.up=stroke(c.h+c.dip,c.h,c.up,a);
    this.spans=[this.down.duration,this.up.duration,c.pre,video,0,c.post];
    this.other=this.spans.reduce((a,b)=>a+b);
    this.front=Math.min(c.bottom,c.n);
    this.initial=(this.other+c.first)*this.front;
    this.regular=this.other+c.normal;
    this.total=this.initial+this.regular*(c.n-this.front);
  }
  spansFor(i){
    const spans=this.spans.slice();spans[4]=i<=this.front?this.c.first:this.c.normal;
    return spans;
  }
  time(i,stage=0,mix=0){
    const before=(i<=this.front?(i-1)*(this.other+this.c.first):this.initial+(i-this.front-1)*this.regular);
    const spans=this.spansFor(i);
    return before+spans.slice(0,stage).reduce((a,b)=>a+b,0)+spans[stage]*mix;
  }
  at(t){
    const c=this.c;
    t=clamp(t,0,this.total);
    const i=clamp(1+(t<this.initial?Math.floor(t/(this.other+c.first)+1e-10):
      this.front+Math.floor((t-this.initial)/this.regular+1e-10)),1,c.n);
    const spans=this.spansFor(i);
    let rest=Math.max(0,t-this.time(i)),stage=0;
    while(stage<5 && rest>=spans[stage]-1e-8)rest-=spans[stage++];
    const z=(i-1)*c.h+(stage===0?this.down.pos(rest):stage===1?this.up.pos(rest):c.h);
    return {i,stage,z,spans,elapsed:clamp(rest,0,spans[stage]),lit:stage===4&&t<this.total,
      complete:t>=this.total,cured:(stage>4||t>=this.total)?i:i-1};
  }
}

// Illustration values only (mm, mm/min, mm/s²). The machine never imports them.
export class Homing {
  constructor(){
    this.segments=[stroke(12,-8,30,5),stroke(-8,-6,30,5),stroke(-6,-8,5,5),stroke(-8,0,30,5)];
    this.spans=this.segments.map(s=>s.duration);
    this.total=this.spans.reduce((a,b)=>a+b);
  }
  time(i,k,f=0){
    return this.spans.slice(0,k).reduce((a,b)=>a+b,0)+this.spans[k]*f;
  }
  at(t){
    let stage=0,rest=clamp(t,0,this.total);
    while(stage<3 && rest>=this.spans[stage])rest-=this.spans[stage++];
    return {i:1,stage,z:this.segments[stage].pos(rest),spans:this.spans,
      elapsed:rest,lit:false,complete:t>=this.total,cured:0};
  }
}

export function level(readings,pitch,probes=null,screws=null){
  if(readings.length!==3||!readings.every(Number.isFinite)||!(pitch>0)||!Number.isFinite(pitch))
    throw Error("请输入三个有符号高度差和正螺距");
  const mean=readings.reduce((a,b)=>a+b)/3;
  if(probes&&screws){
    // Solve the measured plate plane; apply the opposite tilt to the remote
    // adjusters while keeping Z unchanged at the projected centre (0,0).
    const [[xa,ya],[xb,yb],[xc,yc]]=probes,[a,b,c]=readings;
    const det=(xb-xa)*(yc-ya)-(xc-xa)*(yb-ya);
    if(!Number.isFinite(det)||Math.abs(det)<1e-8)throw Error("测点不能共线");
    const sx=((b-a)*(yc-ya)-(c-a)*(yb-ya))/det;
    const sy=((xb-xa)*(c-a)-(xc-xa)*(b-a))/det;
    const delta=screws.map(([x,y])=>-x*sx-y*sy);
    return {spread:Math.max(...readings)-Math.min(...readings),delta,turns:delta.map(v=>v/pitch)};
  }
  return {spread:Math.max(...readings)-Math.min(...readings),delta:readings.map(v=>mean-v),
    turns:readings.map(v=>(mean-v)/pitch)};
}

// Values are signed heights of the hand slide at best focus at each mark,
// not the height of material at the mark. Positive is UP. Decompose them
// into piston (adjust by hand), linear tilt (three screws) and twist (residue).
export function focusTilt(readings,rectWidth,rectDepth,screws,pitch){
  if(readings.length!==4||!readings.every(Number.isFinite)||
    ![rectWidth,rectDepth,pitch].every(v=>Number.isFinite(v)&&v>0))
    throw Error("需要实测标靶跨度、螺距和四个对焦读数");
  const [tl,tr,bl,br]=readings;
  const dx=rectWidth*1280/1440,dy=rectDepth*650/810;
  const sx=((tr-tl)+(br-bl))/(2*dx),sy=((tl-bl)+(tr-br))/(2*dy);
  const delta=screws.map(([x,y])=>sx*x+sy*y);
  return {piston:(tl+tr+bl+br)/4, sx,sy, delta,turns:delta.map(x=>x/pitch),
          residual:Math.abs((tl-tr)-(bl-br))/4};
}
