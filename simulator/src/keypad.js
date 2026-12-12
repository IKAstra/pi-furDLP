// Number entry on a touchscreen with no external or on-screen keyboard.
// Open on the completed click, after touch-up, to avoid a ghost tap on a key.
export function installKeypad(){
  const dialog=document.getElementById("pad");
  const display=dialog.querySelector("output");
  const keys=dialog.querySelector(".digits");
  const ok=document.getElementById("pad-apply");
  let target=null,value="",fresh=false;
  for(const key of ["7","8","9","退格","4","5","6","清空","1","2","3","±","0","."]){
    const b=document.createElement("button");
    b.textContent=key;b.dataset.key=key;
    b.onclick=()=>type(key);keys.append(b);
  }
  function show(){
    display.textContent=value||"—";
    display.classList.toggle("fresh",fresh);
    ok.disabled=!value||!Number.isFinite(Number(value));
  }
  function type(key){
    if(key==="退格")value=value.slice(0,-1);
    else if(key==="清空")value="";
    else if(key==="±")value=value.startsWith("-")?value.slice(1):"-"+value;
    else {
      if(fresh)value="";
      if(value.length>=14)return;
      if(key==="."&&value.includes("."))return;
      if(key==="."&&(!value||value==="-"))value+="0";
      value+=key;
    }
    fresh=false;show();
  }
  function pick(input){
    target=input;
    const holder=input.labels?.[0],name=holder?.firstChild?.textContent||"数值";
    const unit=holder?.querySelector("small")?.textContent;
    dialog.querySelector("h3").textContent=name+(unit?"  ·  "+unit:"");
    value=input.value;fresh=true;show();dialog.showModal();
  }
  document.addEventListener("pointerdown",e=>{
    if(!e.target.matches("input[type=number]")||e.target.disabled)return;
    if(e.pointerType==="mouse"){e.target.removeAttribute("inputmode");return}
    e.target.inputMode="none";
    e.preventDefault();
  });
  document.addEventListener("click",e=>{
    if(!e.target.matches("input[type=number]")||e.target.disabled)return;
    if(e.pointerType!=="touch"&&e.pointerType!=="pen"&&!e.sourceCapabilities?.firesTouchEvents)return;
    e.preventDefault();
    e.target.blur();
    pick(e.target);
  });
  dialog.querySelector("#pad-cancel").onclick=()=>dialog.close();
  ok.onclick=()=>{
    if(ok.disabled)return;
    const input=target;
    dialog.close();
    if(!input?.isConnected)return;
    input.value=String(Number(value));
    for(const event of ["input","change"])input.dispatchEvent(new Event(event,{bubbles:true}));
  };
  dialog.onkeydown=e=>{
    if(/^[.0-9]$/.test(e.key))type(e.key);
    else if(e.key==="Backspace")type("退格");
    else if(e.key==="-")type("±");
    else if(e.key==="Enter")ok.click();
    else return;
    e.preventDefault();
  };
}
