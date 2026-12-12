import {installKeypad} from "./keypad.js";
import {parseRecipe,recipe} from "./recipe.js";
import {storyAt,shots,total as showDuration} from "./story.js";
import spec from "../../mechanics/dimensions.json";
import {View} from "./view.js";
import {defaults,W,H} from "./card.js";
import {clamp,clock,Cycle,Homing,level,focusTilt,phases,homeSteps} from "./process.js";
import {icon,renderIcons} from "./icons.js";

const $=id=>document.getElementById(id);
const all=css=>document.querySelectorAll(css);
const visible=(id,on)=>$(id).hidden=!on;
const num=(v,d=2)=>Number(v.toFixed(d)).toString();
const label=(id,s)=>{if($(id).textContent!==String(s))$(id).textContent=s};
function range(el,v){
  el.value=v;
  el.style.setProperty("--pos",100*(v-Number(el.min))/Math.max(1,el.max-el.min)+"%");
}
let timer;
function toast(msg,warn=false){
  clearTimeout(timer);label("toast",msg);$("toast").classList.toggle("warn",warn);
  visible("toast",true);timer=setTimeout(()=>visible("toast",false),warn?6200:3200);
}
function save(blob,name){
  const href=URL.createObjectURL(blob),link=document.createElement("a");
  link.href=href;link.download=name;document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(href),60000);
}
renderIcons();
installKeypad();
let view,shape,settings={...defaults},cycle,home=new Homing(),state;
let page="demo",cal="level",playing=false,spin=false,interrupted=false;
let t=0,homeT=0,form="print",section=false,showLabels=true;
let token=0,frameInFlight=false,desired=1,current=0,busy=false,loading=false;
let rawFrame=null,maskData=null;
let work,sourceFile=null,activeFile=null;
const raw=$("raw-canvas"),rawContext=raw.getContext("2d",{alpha:false});
const small=$("mask").getContext("2d",{alpha:false});
const isHome=()=>page==="level"&&cal==="home";
const timebase=()=>isHome()?home:cycle;
const currentTime=()=>isHome()?homeT:t;
function setTime(value){if(isHome())homeT=value;else t=value}
const filename=()=>shape.name.replace(/\.[^.]*$/,"").replace(/[\\/:*?"<>|]/g,"_").slice(0,112)||"FurDLP";
function manual(){
  if(view)view.free=true;
  spin=false;$("rotate").classList.remove("active");
}
try{
  view=new View($("viewport"),event=>{
    if(event==="manual")manual();
    if(event==="lost")toast("显卡上下文中断，请重新载入工作台",true);
  });
}catch(e){
  console.error(e);visible("fallback",true);
  document.querySelector(".tools").hidden=true;
}
function setupWorker(){
  const url=URL.createObjectURL(new Blob([$("engine").textContent],{type:"text/javascript"}));
  const worker=new Worker(url);URL.revokeObjectURL(url);
  worker.onmessage=({data})=>receive(data);
  worker.onerror=e=>{
    visible("boot",false);endBusy();
    toast("离线引擎出错 "+e.message,true);
  };
  return worker;
}
work=setupWorker();
function send(type,extra={}){
  if(type!=="frame"){++token;frameInFlight=false}
  work.postMessage({type,token,...extra});
}
function setBusy(text,cancel=true){
  busy=true;setPlaying(false);
  document.querySelector("main").inert=true;
  document.querySelector("header").inert=true;
  visible("progress",true);
  $("progress").querySelector("progress").removeAttribute("value");
  label("progress-label",text);visible("cancel",cancel);
}
function endBusy(){
  busy=false;visible("progress",false);
  document.querySelector("main").inert=false;document.querySelector("header").inert=false;
}
function load(file=null,restore=false){
  if(busy&&!restore)return;
  const fromCard=file&&/\.fdp$/i.test(file.name);
  if(file&&!/\.(stl|obj|fdp)$/i.test(file.name))return toast("支持 STL、OBJ、FDP 文件",true);
  clearTimeout(timer);visible("toast",false);
  activeFile=file;loading=true;
  if(shape)setBusy(fromCard?"逐层校验任务…":"检查模型网格…",true);
  let next=file&&!restore?{...settings,rx:0,ry:0,rz:0,scale:100}:{...defaults};
  if(!shape&&location.hash==="#slice"){
    try{
      const data=localStorage.getItem(recipeKey);
      if(data){
        next=parseRecipe(JSON.parse(data));
        toast("已载入本机常用工艺");
      }
    }catch{toast("未能读取常用工艺，已使用示例参数",true)}
  }
  send(fromCard?"card":"model",{file,settings:restore?settings:next});
}
function cancel(){
  if(loading){
    work.terminate();work=setupWorker();endBusy();
    load(sourceFile,true);visible("cancel",false);
  }else{
    send("cancel");endBusy();toast("已取消导出");
  }
}
function apply(){
  if(!shape||shape.card||busy)return;
  setPlaying(false);
  send("place",{settings});
  $("export").disabled=true;$("play").disabled=true;
}
function frame(index){
  desired=index;
  if(frameInFlight||current===index||!shape||shape.warning||busy)return;
  frameInFlight=true;
  send("frame",{index});
}
function receive(msg){
  if(msg.token!==token)return;
  if(msg.type==="error"){
    visible("boot",false);endBusy();loading=false;
    if(msg.op==="frame")frameInFlight=false;
    if(msg.op==="place"||msg.op==="frame"){
      if(shape)shape.warning=msg.message;
      warn(msg.message);setPlaying(false);
    }
    toast(msg.message,true);return;
  }
  if(msg.type==="progress"){
    const pct=msg.i/msg.n;
    $("progress").querySelector("progress").value=pct;
    label("progress-label",(loading?"逐层校验 ":"生成切片 ")+msg.i+" / "+msg.n+"  ·  "+Math.round(pct*100)+"%");
    return;
  }
  if(msg.type==="shape"){
    const first=!shape;
    const frac=cycle?t/cycle.total:.4;
    if(loading){
      sourceFile=activeFile;
      form="print";interrupted=false;visible("fault",false);
      current=0;
    }
    shape=msg;
    if(!msg.card){settings={...msg.cfg};delete settings.n}
    current=0;frameInFlight=false;rawFrame=null;small.clearRect(0,0,640,360);
    label("ratio","");
    cycle=msg.warning?null:new Cycle(msg.cfg);
    if(cycle)t=loading?cycle.time(Math.max(1,Math.round(msg.cfg.n*.41)),4,.42):frac*cycle.total;
    if(first){
      const requested=location.hash.slice(1);
      if(["demo","slice","level"].includes(requested))page=requested;
    }
    view?.setModel(msg);
    warn(msg.warning);
    if(loading)mode(page);else {syncJob();makePhases();update()}
    loading=false;
    visible("boot",false);endBusy();
    if(cycle)frame(state.i);
    return;
  }
  if(msg.type==="frame"){
    frameInFlight=false;
    if(msg.index!==desired)return frame(desired);
    current=msg.index;
    rawFrame=msg.mask;
    if(!maskData) maskData=rawContext.createImageData(W,H);
    const a=maskData.data;
    for(let i=0;i<rawFrame.length;i++){
      a[4*i]=a[4*i+1]=a[4*i+2]=rawFrame[i];a[4*i+3]=255;
    }
    rawContext.putImageData(maskData,0,0);
    small.globalCompositeOperation="source-over";
    small.drawImage(raw,0,0,640,360);
    small.globalCompositeOperation="multiply";small.fillStyle="#b1d8ff";small.fillRect(0,0,640,360);
    small.globalCompositeOperation="lighter";small.fillStyle="#0b1117";small.fillRect(0,0,640,360);
    label("ratio",num(msg.ratio*100,2)+" %");label("mask-title","L"+current+" / "+shape.cfg.n);
    view?.setTexture(msg.mask,current,msg.prior);
    if(state)view?.pose(state);
  }
  if(msg.type==="exported"){
    endBusy();
    const name=filename()+"."+msg.ext;
    save(msg.blob,name);
    toast(name+"  ·  "+num(msg.blob.size/1048576)+" MiB  ·  已发起下载");
  }
}
function warn(message){
  visible("problem",!!message);label("problem",message||"");
  for(const id of ["play","export","demo-link","time","layer","prev","next","zoom","interlock"])
    $(id).disabled=!!message;
  if(message&&page!=="slice")mode("slice");
}
function syncJob(){
  const {cfg:c,name,dims,idx,volume,card}=shape;
  label("filename",name);$("filename").title=name;
  label("layer-count",cycle?c.n:"—");
  $("layer").max=cycle?c.n:1;
  label("height",num(c.h*1000,3)+" μm");
  label("field",num(c.w,3)+" × "+num(c.d,3)+" mm");
  const info=card?"任务幅面 · "+dims.map(x=>num(x,2)).join(" × ")+" mm":
     dims.map(x=>num(x,2)).join(" × ")+" mm   ·   "+(idx.length/3).toLocaleString()+" 面";
  label("model-info",info);
  label("scene-title",page==="slice"?name:page==="level"?({level:"成型平台调平",home:"Z 轴双次回零",optic:"成像幅面",focus:"光机调节座"})[cal]:"顶投下沉式 DLP");
  label("eyebrow",page==="slice"?"BUILD  /  01":page==="level"?"CALIBRATION  /  05":"FURDLP  /  05");
  label("scene-sub",page==="slice"?card?"截面重建 · 仅预览":num(volume/1000,2)+" cm³   ·   已居中贴底":
    page==="level"?"4040 铝型材   ·   改造示意":"4040 铝型材   ·   单轴成型");
  label("mode-title",page==="slice"?"模型切片":"打印预演");
  label("chip",page==="slice"?(card?"已切片":"毫米制"):"模拟");
  label("sim-note",page==="slice"?"原生曝光图  ·  1920 × 1080":
    (view?.mm<.999?"模型按比例适配 · ":"结构示意 · ")+"无硬件输出");
  for(const id of ["save-model","fit","option-tabs","form"])visible(id,!card);
  visible("readonly",card);visible("recipe",page==="slice"&&!card);
  $("edit").innerHTML=icon("tune")+(card?"查看切片":"调整参数");
  $("export").innerHTML=icon("download")+(card?"另存 FDP":"切片并导出 FDP");
  if(!cycle){
    label("layer-now","—");rawFrame=null;current=0;
    view?.pose({i:1,stage:0,z:0,cured:0,lit:false});
  }
}

function mode(next){
  if(!shape)return;
  if(interrupted&&next!=="demo"){toast("请先复位模拟互锁");return}
  if(!cycle&&next==="demo"){next="slice";toast("请先解决切片参数提示",true)}
  page=next;
  setPlaying(false);spin=false;$("rotate").classList.remove("active");
  document.body.dataset.page=page;
  document.querySelector("aside").scrollTop=0;
  all("#tabs button").forEach(el=>el.classList.toggle("active",el.dataset.page===page));
  const slice=page==="slice",demo=page==="demo",level=page==="level";
  visible("job",!level);visible("cal",level);
  visible("timeline",demo||isHome());visible("object-actions",slice);
  visible("metrics",demo);visible("config",slice);
  visible("back",level);visible("edit",demo);visible("interlock",demo);
  visible("export",slice);visible("labels",!slice);visible("section",slice);
  visible("tour",demo);visible("levelling",cal==="level");
  visible("homing",cal==="home");visible("optics",cal==="optic");visible("focus",cal==="focus");
  if(level||shape.card)optics();
  all("#cal-tabs button").forEach(el=>el.classList.toggle("active",el.dataset.cal===cal));
  const target=level?cal:page;
  if(view){
    view.panels=showLabels;view.slice=section;
    view.setMode(target==="optic"||target==="focus"?"level":target);
    if(target==="optic"||target==="focus")view.focus(target==="optic"?"optic":"cradle",true);
  }
  const presets=slice?{model:"立体",top:"俯视",front:"正视",side:"右视"}:
    demo?{full:"整机",optic:"光路",rail:"Z 轴",plate:"平台"}:
    cal==="level"?{level:"调节座",plate:"测点",full:"整机"}:
    (cal==="optic"||cal==="focus")?{cradle:"光机座",optic:"光路",full:"整机"}:{home:"原点",optic:"光路",full:"整机"};
  $("cameras").replaceChildren();
  for(const [name,title] of Object.entries(presets)){
    const btn=document.createElement("button");btn.dataset.view=name;btn.textContent=title;
    btn.onclick=()=>{manual();setFocus(name)};
    $("cameras").append(btn);
  }
  markCamera();
  syncJob();makePhases();makeForm();update();
}

function markCamera(){
  all("#cameras button").forEach(el=>el.classList.toggle("active",el.dataset.view===view?.view));
}
function setFocus(name){
  if(!view)return;
  view.free=false;view.focus(name);
  markCamera();
}
function makePhases(){
  const base=timebase();
  $("phases").replaceChildren();
  label("total",base?clock(base.total):"—");
  if(!base)return;
  const names=isHome()?homeSteps:phases;
  document.querySelector(".phase-caption").textContent=isHome()?"定位步骤":"本层周期";
  names.forEach((name,j)=>{
    const btn=document.createElement("button");btn.innerHTML=name+"<span></span>";
    btn.onclick=()=>{
      if(interrupted)return;
      setPlaying(false);
      setTime(base.time(state.i,j,.45));
      update();
    };
    if(!isHome()&&j===4)btn.classList.add("light");
    $("phases").append(btn);
  });
}
function update(){
  const base=timebase();
  if(!base)return;
  const time=currentTime(),s=state=base.at(time);
  if(interrupted)s.lit=false;
  const d=s.spans[s.stage];
  range($("time"),Math.round(time/base.total*10000));
  label("elapsed",clock(time));
  all("#phases button").forEach((el,j)=>{
    el.classList.toggle("past",j<s.stage);
    el.classList.toggle("active",j===s.stage&&!interrupted);
    el.disabled=s.spans[j]===0||interrupted;
    const val=num(s.spans[j],2)+"s";
    if(el.lastElementChild.textContent!==val)el.lastElementChild.textContent=val;
  });
  if(isHome()){
    label("home-stage",s.complete?"已对准液面":homeSteps[s.stage]);
    label("home-z",s.z.toFixed(3)+" mm");
    label("home-input",s.z< -7.94?"已触发":"未触发");
  }else{
    frame(s.i);
    const c=shape.cfg;
    range($("layer"),s.i);
    $("prev").disabled=s.i===1||interrupted;
    $("next").disabled=s.i===c.n||interrupted;
    label("layer-now",String(s.i).padStart(3,"0"));
    label("stage",interrupted?"已停机":s.complete?"已完成":["平台下沉","回到层位","静置流平","等待稳帧","蓝光曝光","黑场等待"][s.stage]);
    label("remaining",interrupted||s.complete?"—":(d-s.elapsed).toFixed(1)+" / "+num(d,2)+" s");
    $("phase-bar").firstElementChild.style.width=100*(s.complete?1:d?s.elapsed/d:0)+"%";
    $("metrics").classList.toggle("lit",s.lit);
    label("z",s.z.toFixed(3));label("duration",num(s.spans[4],3));
  }
  if(view)view.pose(s);

}
function setPlaying(next){
  playing=next; $("play").innerHTML=icon(next?"pause":"play",20);
  $("play").setAttribute("aria-pressed",String(next));
}
function play(){
  const base=timebase();
  if(!base||interrupted||busy)return;
  if(currentTime()>=base.total)setTime(0);
  setPlaying(!playing);update();
}
function seekLayer(i){
  if(!cycle||interrupted||busy||page==="level")return;
  setPlaying(false);t=cycle.time(clamp(i,1,shape.cfg.n),4,.5);update();
}
function block(fault){
  interrupted=fault;setPlaying(false);
  visible("fault",fault);
  for(const id of ["play","time","speed","tour","restart","interlock","edit","layer"])$(id).disabled=fault;
  if(!fault)t=0;
  update();
}

const fields={
  print:[["h","层高","mm",.01],["aa","抗锯齿"],["first","底层曝光","s",.1],["bottom","底层数","层",1],
    ["normal","普通层曝光","s",.1],["travel","可用 Z 行程","mm",1],["w","成像宽 X","mm",.01],["d","成像深 Y","mm",.01]],
  place:[["scale","等比缩放","%",1],["rz","绕 Z 旋转","°",15],["rx","绕 X 旋转","°",15],["ry","绕 Y 旋转","°",15],
    ["mx","输出水平镜像"],["my","输出垂直镜像"]],
  motion:[["dip","额外下沉","mm",.1],["pre","曝光前流平","s",.1],["down","下沉速度","mm/min",1],
    ["up","回位速度","mm/min",1],["post","曝光后暗置","s",.1]]
};
function makeForm(){
  const root=$("form");root.replaceChildren();
  all("#option-tabs button").forEach(el=>el.classList.toggle("active",el.dataset.form===form));
  for(const [key,title,unit,step] of fields[form]){
    const wrap=document.createElement("label");
    wrap.htmlFor="opt-"+key;
    const input=document.createElement(key==="aa"?"select":"input");
    input.id=wrap.htmlFor;
    if(key==="mx"||key==="my"){
      input.type="checkbox";input.checked=settings[key];wrap.className="check";
      wrap.append(input,document.createTextNode(title));
    }else{
      const holder=document.createElement("span");
      wrap.append(document.createTextNode(title),holder);holder.append(input);
      if(key==="aa"){
        for(const [v,name] of [[1,"关闭"],[2,"2 × 2"],[4,"4 × 4"]])input.add(new Option(name,v));
      }else{
        input.type="number";input.step=String(step);input.required=true;
        const txt=document.createElement("small");txt.textContent=unit;holder.append(txt);
        if(unit==="mm/min")wrap.className="wide";
      }
      input.value=settings[key];
    }
    input.onchange=()=>{
      if(!input.value&&input.type==="number"){
        input.value=settings[key];toast("数值为空，已恢复上次设置");return;
      }
      settings[key]=input.type==="checkbox"?input.checked:Number(input.value);
      apply();
    };
    input.onkeydown=e=>{if(e.key==="Enter")input.blur()};
    root.append(wrap);
  }
  if(form==="place"){
    const b=document.createElement("button");b.className="full";b.textContent="重置摆放与镜像";
    b.onclick=()=>{for(const k of fields.place)settings[k[0]]=defaults[k[0]];makeForm();apply()};
    root.append(b);
  }
  if(form==="motion"){
    const p=document.createElement("p");
    p.textContent="Z 正向向下。每层先越过目标层位，再回到该层，等待树脂流平后曝光。";
    root.append(p);
  }
}
function fit(){
  if(shape.card||busy)return;
  const [x,y,h]=shape.dims, c=settings;
  const limit=Math.floor((c.travel-c.dip)/c.h)*c.h;
  const factor=Math.min(c.w/x,c.d/y,limit/h)*.95;
  if(!(factor>0&&Number.isFinite(factor)))return toast("请检查成像宽高与 Z 行程",true);
  settings.scale=Math.floor(c.scale*factor*1000)/1000;
  form="place";makeForm();apply();
}

function levelData(values){
  const root=$("level-entries");
  root.replaceChildren();
  ["A · 左前","B · 右前","C · 后中"].forEach((str,i)=>{
    const p=document.createElement("div");p.className="level-field";
    p.innerHTML='<label for="gauge'+i+'">'+str+'</label><input id="gauge'+i+'" type="number" step=".01" value="'+values[i]+'"><b></b>';
    p.querySelector("input").oninput=correct;
    root.append(p);
  });
  correct();
}
function correct(){
  const readings=[...all("#level-entries input")].map(el=>el.valueAsNumber);
  try{
    const {delta,turns,spread}=level(readings,$("pitch").valueAsNumber,spec.gauge_points,spec.adjusters);
    all("#level-entries b").forEach((out,i)=>{
      out.textContent=Math.abs(turns[i])<.0001?"保持":(delta[i]>0?"升 ":"降 ")+num(Math.abs(turns[i]),3)+" 圈";
      out.title=(delta[i]*1000).toFixed(2)+" μm";
    });
    label("spread",num(spread*1000,2)+" μm");
  }catch{
    all("#level-entries b").forEach(out=>out.textContent="—");label("spread","检查输入");
  }
}
const focusKeys=["tl","tr","bl","br"];
function focusPlan(){
  const ids=["focus-a","focus-b","focus-c"];
  const size=["measured-x","measured-y"].map(id=>$(id).valueAsNumber);
  try{
    const r=focusTilt(focusKeys.map(k=>$("focus-"+k).valueAsNumber),
      ...size,spec.focus_adjusters,$("focus-pitch").valueAsNumber);
    label("focus-mean",num(r.piston,4)+" mm");
    ids.forEach((id,i)=>{
      const mm=r.delta[i],turns=r.turns[i];
      label(id,Math.abs(mm)<1e-5?"保持":(mm>0?"升 ":"降 ")+num(Math.abs(mm),4)+" mm  ·  "+
        num(Math.abs(turns),3)+" 圈");
    });
    label("focus-residual",num(r.residual*1000,2)+" μm");
  }catch{
    for(const id of [...ids,"focus-mean","focus-residual"])label(id,"—");
    label("focus-mean",size.every(v=>v>0)?"待填四角读数":"待测标靶");
  }
}
for(const k of [...focusKeys,"pitch"])$("focus-"+k).oninput=focusPlan;
$("focus-pitch").value=spec.focus_pitch;
$("to-target").onclick=()=>{cal="optic";mode("level")};
$("focus-try").onclick=()=>{
  const ids=["measured-x","measured-y",...focusKeys.map(k=>"focus-"+k)];
  if(ids.some(id=>$(id).value)&&!window.confirm("用示例替换标靶尺寸和四角对焦读数？"))return;
  ids.forEach((id,i)=>$(id).value=[37.5,37.5,-.02,.04,-.04,.02][i]);
  optics();
};
function optics(){
  focusPlan();
  const [w,d]=["x","y"].map(k=>Math.round($("measured-"+k).valueAsNumber*4000/3)/1000);
  const good=w>0&&d>0&&w<=1000&&d<=1000;
  label("optical-result",good?w+" × "+d+" mm":"待测量");
  $("apply-optics").disabled=!good||shape?.card;
  $("apply-optics").onclick=()=>{
    if(!good||shape.card)return;
    settings.w=w;settings.d=d;form="print";mode("slice");makeForm();apply();
  };
}
function target(){
  const canvas=document.createElement("canvas");
  canvas.width=W;canvas.height=H;
  const ctx=canvas.getContext("2d");ctx.fillStyle="black";ctx.fillRect(0,0,W,H);
  ctx.strokeStyle=ctx.fillStyle="white";ctx.lineWidth=2;ctx.strokeRect(240,135,1440,810);
  ctx.font="26px monospace";ctx.textAlign="center";
  ctx.fillText("TOP  /  +Y",960,88);
  ctx.fillText("1440 px  x  810 px",960,1000);
  for(const [i,[x,y]] of [[0,[320,215]],[1,[1600,215]],[2,[320,865]],[3,[1600,865]],[4,[960,540]]]){
    for(let d=1;d<=4;d++){
      for(let n=0;n<6;n++){
        ctx.fillRect(x-44+n*d*2,y-39+(d-1)*20,d,15);
        ctx.fillRect(x+5,y-42+n*d*2+(d-1)*24,39,d);
      }
    }
    ctx.fillText(["TL","TR","BL","BR","+X >"][i],x,i===0||i===1?y+110:y-55);
  }
  canvas.toBlob(b=>save(b,"FurDLP-target-1920x1080.png"));
}
function popup(image=false){
  setPlaying(false);
  if(image&&(!rawFrame||current!==desired))return toast("等待本层图像");
  visible("guide",!image);visible("full-mask",image);$("pop").showModal();
}
$("pitch").oninput=correct;
$("reset-level").onclick=()=>levelData([0,0,0]);
$("example-level").onclick=()=>levelData([.12,-.04,-.08]);
$("measured-x").oninput=$("measured-y").oninput=optics;
$("target").onclick=target;
$("pitch").value=spec.thread_pitch;
levelData([.12,-.04,-.08]);

const recipeKey="FurDLP.Studio3.Recipe";
function recipeInfo(note=""){
  label("recipe-note",note);
  let stored=false;
  try{stored=!!localStorage.getItem(recipeKey)}catch{}
  $("recipe-use").disabled=$("recipe-forget").disabled=!stored;
  $("recipe-pin").disabled=$("recipe-out").disabled=!!shape.warning;
  label("recipe-current",settings.w+" × "+settings.d+" mm   ·   "+num(settings.h*1000,3)+
    " μm   ·   底层 "+settings.first+" s   ·   普通层 "+settings.normal+" s");
}
function useRecipe(obj){
  settings=parseRecipe(obj,settings);
  $("recipes").close();
  form="print";makeForm();apply();
  toast(obj.backend?"已读取机器成像宽高与行程":"已应用工艺，请复核幅面、运动与曝光");
}
$("recipe").onclick=()=>{recipeInfo();$("recipes").showModal()};
$("recipe-close").onclick=()=>$("recipes").close();
$("recipe-pin").onclick=()=>{
  try{
    const obj=recipe(settings,false);
    parseRecipe(obj);localStorage.setItem(recipeKey,JSON.stringify(obj));
    recipeInfo("已保存常用工艺");
  }catch{recipeInfo("未能保存到浏览器，可以导出 JSON 文件")}
};
$("recipe-out").onclick=()=>save(new Blob([JSON.stringify(recipe(settings),null,2)+"\n"],
  {type:"application/json"}),filename()+"-settings.json");
$("recipe-use").onclick=()=>{
  try{useRecipe(JSON.parse(localStorage.getItem(recipeKey)))}
  catch(e){recipeInfo(e.message)}
};
$("recipe-forget").onclick=()=>{
  try{localStorage.removeItem(recipeKey);recipeInfo("已移除本机常用工艺，当前模型参数保持不变")}
  catch{recipeInfo("无法访问本机存储")}
};
$("recipe-reset").onclick=()=>useRecipe(recipe(defaults));
$("recipe-in").onclick=()=>$("recipe-file").click();
$("recipe-file").onchange=async e=>{
  const file=e.target.files[0];e.target.value="";
  if(!file)return;
  try{
    if(file.size>100000)throw Error("参数文件过大");
    const input=JSON.parse(await file.text());
    if($("recipes").open)useRecipe(input);
  }catch(e){recipeInfo(e instanceof SyntaxError?"无法解析 JSON 文件":e.message)}
};
$("open").onclick=$("replace").onclick=()=>{setPlaying(false);$("file").click()};
$("file").onchange=e=>{const file=e.target.files[0];e.target.value="";if(file)load(file)};
$("example").onclick=()=>load();
$("fit").onclick=fit;
$("save-model").onclick=()=>{setBusy("导出已摆放的模型…",false);send("stl")};
$("export").onclick=()=>{
  if(!cycle||busy)return;
  if(shape.card)return save(sourceFile,sourceFile.name);
  setBusy("生成脱机任务…");send("export");
};
$("info").onclick=()=>popup();
$("close").onclick=()=>$("pop").close();
$("zoom").onclick=()=>popup(true);
$("save-png").onclick=()=>raw.toBlob(b=>save(b,filename()+"-"+String(current).padStart(6,"0")+".png"));
$("cancel").onclick=cancel;
all("#tabs button").forEach(el=>el.onclick=()=>mode(el.dataset.page));
all("#option-tabs button").forEach(el=>el.onclick=()=>{form=el.dataset.form;makeForm()});
all("#cal-tabs button").forEach(el=>el.onclick=()=>{
  cal=el.dataset.cal;mode("level");
});
$("edit").onclick=()=>mode("slice");
$("demo-link").onclick=$("back").onclick=()=>mode("demo");
$("play").onclick=play;
$("restart").onclick=()=>{setTime(0);setPlaying(false);update()};
$("time").oninput=e=>{setPlaying(false);setTime(timebase().total*Number(e.target.value)/10000);update()};
let guided=null;
function startGuide(movie=false){
  if(!shape||!cycle||busy||interrupted||guided)return;
  guided={original:{page,cal,t,homeT,section,showLabels},movie,running:!movie,seconds:0,chapter:-1};
  document.body.classList.add("guided");
  document.body.classList.toggle("movie",movie);
  document.querySelector("header").inert=true;
  document.querySelector("aside").inert=true;
  visible("story",true);
  setPlaying(false);
  $("story-play").innerHTML=icon("pause");
  showLabels=true;
  showFrame(0);
}
function showFrame(seconds){
  guided.seconds=seconds;
  const s=storyAt(seconds,cycle,home);
  if(guided.chapter!==s.k){
    guided.chapter=s.k;
    cal=s.view==="home"?"home":"level";
    mode(s.page);
    const text=shape.card&&s.k===1?"已验证 FDP 图案和运动参数。三维外形仅作预览，右侧显示实际曝光图。":s.subtitle;
    label("story-title",s.title);label("story-desc",text); label("story-num",String(s.k+1).padStart(2,"0"));
    $("story-prev").disabled=!s.k;$("story-next").disabled=s.k===shots.length-1;
    if(view){view.free=false;view.resize();view.focus(s.view,true)}
    document.querySelector("aside").scrollTop=0;
  }
  if(view){
    view.slice=s.cut;
    view.focus(s.view,true);
    const at=view.control.target;
    const pos=view.camera.position.sub(at);
    if(s.k===6)pos.multiplyScalar(.68);
    const x=pos.x,y=pos.y;
    pos.x=x*Math.cos(s.angle)-y*Math.sin(s.angle);
    pos.y=x*Math.sin(s.angle)+y*Math.cos(s.angle);
    pos.add(at);view.control.update();
  }
  setTime(s.moment);
  $("story-progress").firstElementChild.style.width=(seconds/showDuration*100)+"%";
  update();
}
function stopGuide(){
  if(!guided)return;
  const prev=guided.original;
  guided=null;document.body.classList.remove("guided","movie");
  document.querySelector("header").inert=false;
  document.querySelector("aside").inert=false;
  visible("story",false);
  ({cal,t,homeT,section,showLabels}=prev);
  mode(prev.page);
  if(view)view.resize();
}
function playGuide(){
  if(guided.seconds>=showDuration)showFrame(0);
  guided.running=!guided.running;
  $("story-play").innerHTML=icon(guided.running?"pause":"play");
}
$("tour").onclick=()=>startGuide();
$("story-play").onclick=playGuide;
$("story-close").onclick=stopGuide;
$("story-prev").onclick=()=>showFrame(shots[Math.max(0,guided.chapter-1)][0]);
$("story-next").onclick=()=>showFrame(shots[Math.min(shots.length-1,guided.chapter+1)][0]);
if(RECORD_FRAMES){
  window.storyDuration=showDuration;
  window.renderStudio=async elapsed=>{
    if(!guided)startGuide(true);
    showFrame(elapsed);
    const limit=performance.now()+12000;
    while((frameInFlight||current!==desired)&&performance.now()<limit)
      await new Promise(resolve=>setTimeout(resolve,5));
    if(current!==desired)throw Error("Layer timeout");
    view?.render(performance.now());
    return guided.chapter;
  };
}
$("layer").oninput=e=>seekLayer(Number(e.target.value));
$("prev").onclick=()=>seekLayer(state.i-1);
$("next").onclick=()=>seekLayer(state.i+1);
$("interlock").onclick=()=>block(true);
$("clear-fault").onclick=()=>block(false);
$("rotate").onclick=()=>{spin=!spin;$("rotate").classList.toggle("active",spin)};
$("reset-view").onclick=()=>{manual();setFocus(page==="demo"?"full":page==="slice"?"model":cal==="focus"?"cradle":cal)};
$("labels").onclick=()=>{
  showLabels=!showLabels;view.panels=showLabels;view.dirty=true;$("labels").classList.toggle("active",showLabels);
};
$("section").onclick=()=>{section=!section;view.slice=section;$("section").classList.toggle("active",section);update()};
$("expand").onclick=async()=>{
  try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen()}
  catch{toast("此浏览器限制全屏，请使用 F11")}
};
window.addEventListener("dragover",e=>{e.preventDefault();if(!busy)document.body.classList.add("drag")});
window.addEventListener("dragleave",e=>{if(!e.relatedTarget)document.body.classList.remove("drag")});
window.addEventListener("drop",e=>{
  e.preventDefault();document.body.classList.remove("drag");
  if(!guided&&!document.querySelector("dialog[open]")&&e.dataTransfer.files[0])load(e.dataTransfer.files[0]);
});
window.addEventListener("keydown",e=>{
  if(guided){
    if(e.key==="Escape")stopGuide();
    else if(e.code==="Space"){e.preventDefault();playGuide()}
    else if(e.key==="ArrowLeft")$("story-prev").click();
    else if(e.key==="ArrowRight")$("story-next").click();
    return;
  }
  if(!shape||busy||document.querySelector("dialog[open]")||["INPUT","SELECT","TEXTAREA"].includes(e.target.tagName))return;
  if(e.code==="Space"&&(page==="demo"||isHome())){e.preventDefault();play()}
  if((e.key==="ArrowRight"||e.key==="ArrowLeft")&&state)seekLayer(state.i+(e.key==="ArrowRight"?1:-1));
});
document.addEventListener("visibilitychange",()=>{if(document.hidden)setPlaying(false)});
let last=performance.now(),prev=0;
function tick(now){
  const dt=clamp((now-last)/1000,0,.12);last=now;
  if(guided?.running){
    const time=Math.min(showDuration,guided.seconds+dt);
    showFrame(time);
    if(time>=showDuration){
      guided.running=false;$("story-play").innerHTML=icon("restart");
    }
  }
  if(playing&&timebase()){
    const base=timebase();
    setTime(Math.min(base.total,currentTime()+dt*parseFloat($("speed").value)));
    if(now-prev>25||currentTime()===base.total){update();prev=now}
    if(currentTime()>=base.total)setPlaying(false);
  }
  if(view){
    if(spin){
      const target=view.control.target;
      const pos=view.camera.position.sub(target);
      const x=pos.x,y=pos.y,r=dt*.22;
      pos.x=x*Math.cos(r)-y*Math.sin(r);pos.y=x*Math.sin(r)+y*Math.cos(r);pos.add(target);
      view.dirty=true;
    }
    view.render(now);
  }
  requestAnimationFrame(tick);
}
load();
requestAnimationFrame(tick);
