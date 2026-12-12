import spec from "../../mechanics/dimensions.json";
import * as T from "three";
import {RoomEnvironment} from "three/addons/environments/RoomEnvironment.js";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {machine,group,box,metal,surface,screws,upperContact,lowerContact} from "./machine.js";
import {W,H} from "./card.js";

const v=(...x)=>new T.Vector3(...x);
function grid(g,size,step,z,opacity){
  const lines=[];
  for(let i=-size;i<=size;i+=step)lines.push(i,-size,z,i,size,z,-size,i,z,size,i,z);
  const geo=new T.BufferGeometry();geo.setAttribute("position",new T.Float32BufferAttribute(lines,3));
  const mat=new T.LineBasicMaterial({transparent:true,opacity,color:0x9bb0bf,depthWrite:false});
  g.add(new T.LineSegments(geo,mat));
}
function corners(g,w,d){
  const t=Math.min(w,d)*.09,lines=[];
  for(const x of [-1,1]) for(const y of [-1,1]){
    const a=x*w/2,b=y*d/2;
    lines.push(a-t*x,b,0,a,b,0,a,b,0,a,b-t*y,0);
  }
  const geo=new T.BufferGeometry();geo.setAttribute("position",new T.Float32BufferAttribute(lines,3));
  const l=new T.LineSegments(geo,new T.LineBasicMaterial({color:0xff9551}));
  g.add(l);return l;
}
function discard(g){
  g.traverse(o=>{o.geometry?.dispose();if(o.material&&o.material!==metal)o.material.dispose()});
  g.clear();
}
const views={
  // look-at, viewing direction (Z up), vertical span for landscape.
  full:[[0,0,240],[-.45,-1,.48],806],
  optic:[[0,0,260],[-.44,-1,.48],365],
  rail:[[106,0,280],[.26,-1,.25],408],
  plate:[[0,0,178],[-.24,-1,.93],196],
  level:[[60,0,346],[.35,-1,2.03],182],
  cradle:[[6,10,401],[-.31,-1,-1.57],254],
  home:[[100,-18,343],[-.41,-1,.23],151]
};

export class View{
  constructor(holder,announce){
    this.holder=holder;this.announce=announce;
    const renderer=this.renderer=new T.WebGLRenderer({antialias:true,alpha:true,powerPreference:"high-performance"});
    renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,1.75));
    renderer.localClippingEnabled=true;
    renderer.toneMapping=T.ACESFilmicToneMapping;
    renderer.toneMappingExposure=.92;
    renderer.shadowMap.enabled=true;
    renderer.shadowMap.type=T.PCFSoftShadowMap;
    renderer.domElement.setAttribute("aria-label","FurDLP 三维视图，可拖动旋转和滚轮缩放");
    holder.prepend(renderer.domElement);
    const scene=this.scene=new T.Scene();
    const camera=this.camera=new T.PerspectiveCamera(28,1,1,5000);
    camera.up.set(0,0,1);
    camera.position.set(600,-1000,660);
    const controls=this.control=new OrbitControls(camera,renderer.domElement);
    controls.enableDamping=true;
    controls.dampingFactor=.17;
    controls.rotateSpeed=.6;
    controls.zoomSpeed=.85;
    controls.minDistance=12;
    controls.maxDistance=4100;
    controls.maxPolarAngle=Math.PI*.93;
    controls.addEventListener("change",()=>this.dirty=true);
    controls.addEventListener("start",()=>{this.tween=null;this.announce("manual")});
    const generator=new T.PMREMGenerator(renderer);
    const room=new RoomEnvironment();
    scene.environment=generator.fromScene(room,.04).texture;
    generator.dispose();room.dispose();
    scene.environmentIntensity=.63;
    const key=this.key=new T.DirectionalLight(0xfef9f2,1.95);
    key.position.set(-390,-500,861);
    key.castShadow=true;key.shadow.mapSize.set(2048,2048);
    Object.assign(key.shadow.camera,{left:-430,right:430,bottom:-430,top:430,near:5,far:2000});
    key.shadow.normalBias=.27;key.shadow.bias=-.00024;key.shadow.radius=3;
    const rim=new T.DirectionalLight(0xb0dafa,2.05);
    rim.position.set(240,490,650);
    const fill=new T.DirectionalLight(0xcccfff,.79);
    fill.position.set(700,-60,10);
    const ambient=new T.HemisphereLight(0xeef4ff,0x8b94a3,.73);ambient.position.set(0,0,100);
    scene.add(key,key.target,rim,fill,ambient);
    const machineGroup=this.machineGroup=group(scene);
    this.rig=machine(machineGroup);
    grid(machineGroup,1760,40,-12.3,.078);
    const shade=new T.Mesh(new T.PlaneGeometry(1600,1600),new T.ShadowMaterial({opacity:.24}));
    shade.receiveShadow=true;shade.position.z=-12.1;machineGroup.add(shade);
    this.base=group(scene);
    this.clipping=new T.Plane(v(0,0,-1),surface);
    this.modelMat=new T.MeshStandardMaterial({color:0x66bcc6,metalness:.29,roughness:.32,
      side:T.DoubleSide,clippingPlanes:[this.clipping],clipShadows:true});
    this.mesh=new T.Mesh(new T.BufferGeometry(),this.modelMat);
    this.mesh.castShadow=this.mesh.receiveShadow=true;
    scene.add(this.mesh);
    this.texture=new T.DataTexture(new Uint8Array(W*H),W,H,T.RedFormat);
    this.texture.needsUpdate=true;
    this.texture.magFilter=T.LinearFilter;
    this.texture.minFilter=T.LinearFilter;
    this.mask=new T.Mesh(new T.PlaneGeometry(1,1),new T.ShaderMaterial({
      uniforms:{photo:{value:this.texture},color:{value:new T.Color(0x80d9ff)}},
      vertexShader:"varying vec2 coord; void main(){coord=vec2(uv.x,1.-uv.y);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}",
      fragmentShader:"varying vec2 coord;uniform sampler2D photo;uniform vec3 color;void main(){float d=texture2D(photo,coord).r;if(d<.002)discard;gl_FragColor=vec4(color,d);}",
      side:T.DoubleSide,transparent:true,depthWrite:false
    }));
    this.mask.renderOrder=7;
    this.cap=new T.Mesh(this.mask.geometry,this.mask.material.clone());
    this.cap.material.uniforms.color.value.setRGB(.19,.62,.67);
    this.cap.material.depthWrite=true;
    this.cap.renderOrder=1;
    this.priorTexture=this.texture.clone();
    this.priorTexture.source=new T.Source({data:new Uint8Array(W*H),width:W,height:H});
    this.priorTexture.needsUpdate=true;
    scene.add(this.mask,this.cap);
    this.hud=document.getElementById("annotations");
    this.axis=document.getElementById("axis");
    this.panels=true;this.dirty=true;
    this.mode="demo";this.view="full";this.slice=false;
    this.labels=[];
    new ResizeObserver(()=>this.resize()).observe(holder);
    this.resize();
    this.focus("full",true);
    renderer.domElement.addEventListener("webglcontextlost",()=>this.announce("lost"));
  }

  resize(){
    const {clientWidth:w,clientHeight:h}=this.holder;
    if(!w||!h)return;
    this.renderer.setSize(w,h,false);
    this.camera.aspect=w/h;this.camera.updateProjectionMatrix();
    if(this.view&&!this.free) this.focus(this.view,true);
    this.dirty=true;
  }

  setModel(shape){
    const {dims,points,idx,cfg:c}=shape;
    this.shape=shape;this.maskIndex=0;
    const geo=new T.BufferGeometry();
    geo.setAttribute("position",new T.BufferAttribute(points,3));
    geo.setIndex(new T.BufferAttribute(idx,1));
    geo.computeVertexNormals();
    this.mesh.geometry.dispose();this.mesh.geometry=geo;
    const size=Math.max(c.w,c.d,dims[0],dims[1],dims[2],1);
    discard(this.base);
    if(Number.isFinite(size)&&size<1e5){
      this.build=group(this.base);
      this.build.scale.setScalar(55/size);
      const plate=box(this.build,0,0,-size*.014,c.w,c.d,size*.023,
        new T.MeshStandardMaterial({color:0x435465,metalness:.6,roughness:.62}),size*.003);
      plate.receiveShadow=true;
      grid(this.build,size,size/20,-size*.0015,.19);
      corners(this.build,c.w,c.d);
      this.cutline=corners(this.build,c.w,c.d);
    }
    this.mm=Math.min(1,70/Math.max(c.w,c.d),spec.usable_dip/(c.n*c.h+c.dip));
    this.sampleScale=55/size;
    this.dirty=true;
    if(this.mode==="slice"&&!this.free) this.focus(this.view,true);
  }

  setTexture(mask,index,prior){
    this.texture.image.data=mask;this.texture.needsUpdate=true;this.maskIndex=index;this.dirty=true;
    if(prior){
      this.priorTexture.image.data=prior;this.priorTexture.needsUpdate=true;
    }
  }

  setMode(mode){
    this.mode=mode;
    this.machineGroup.visible=mode!=="slice";this.base.visible=!this.machineGroup.visible;
    this.modelMat.color.set(mode==="slice"?0xec8747:0x53c6d1);
    const extent=mode==="slice"?60:430;
    Object.assign(this.key.shadow.camera,{left:-extent,right:extent,bottom:-extent,top:extent});
    this.key.shadow.camera.updateProjectionMatrix();
    this.key.shadow.normalBias=mode==="slice"?.025:.27;
    this.focus(mode==="slice"?"model":mode==="level"?"level":mode==="home"?"home":"full",true);
  }

  focus(name,immediate=false){
    const {camera,control}=this;
    const changed=this.view!==name||this.labelMode!==this.mode;
    this.view=name;this.free=false;
    // Hide the assembly on the near side for unobstructed inspection views.
    this.rig.optics.visible=!(this.mode==="level"&&["level","plate"].includes(name));
    this.rig.carriage.visible=this.rig.body.visible=this.rig.screw.visible=name!=="cradle";
    const modelSize=this.shape?.dims[2]*this.sampleScale||20;
    const target=v(0,0,modelSize*.42);
    let dir=v(.73,-1,.84),span=Math.max(76,modelSize*1.68);
    if(views[name]){
      const [t,d,h]=views[name];target.set(...t);dir=v(...d);span=h;
    }else if(name==="top"){dir=v(0,-.001,1);span=70}
    else if(name==="front")dir=v(0,-1,.02);
    else if(name==="side")dir=v(1,0,.02);
    const aspect=camera.aspect||1;
    span*=Math.max(1,(name==="full"?.96:1.16)/aspect);
    const dest=dir.normalize().multiplyScalar(span/(2*Math.tan(camera.fov*Math.PI/360))).add(target);
    if(immediate){
      this.tween=null;
      camera.position.copy(dest);control.target.copy(target);control.update();
    }else{
      this.tween={start:performance.now(),from:camera.position.clone(),dest,
         first:control.target.clone(),target};
    }
    if(changed||!this.labels.length&&this.mode!=="slice")this.makeLabels();
    this.dirty=true;
  }

  makeLabels(){
    this.labelMode=this.mode;
    this.hud.replaceChildren();
    let info=[];
    if(this.mode==="level"){
      const plate=this.view==="plate", pts=plate?spec.gauge_points:screws;
      if(this.view==="level"||plate)info=pts.map(([x,y],i)=>["ABC"[i]+(plate?"  测点":"  调节"),x,y,
        surface+(plate?0:spec.fixed_height+16),i===0?-1:1,i===2?-17:15,true]);
      else if(this.view==="cradle")info=spec.focus_adjusters.map(([x,y],i)=>
        ["F"+(i+1)+"  调节",x,y,spec.focus_base_z-spec.focus_base[2]/2-6,
          i===1?1:-1,i===2?-25:25]);
      else if(this.view==="optic")info=[["光机调节座",-50,-37,381,-1,19],["投影面",35,-30,surface,1,-30]];
      else if(this.view==="full")info=[["干区调平座",45,-32,358,1,-8],["成型平台",-44,-33,180,-1,13]];
    }else if(this.mode==="home"||this.view==="rail"){
      info=[["上方 HOME",110,-55,upperContact,-1,-25],["触发挡片",102,-49,335,-1,37,true],
        ["下限位",110,-55,lowerContact,-1,31]];
    }else if(this.mode==="demo"){
      if(this.view==="full") info=[
        ["手摇升降",0,103,553,-1,18],["DLP4710 光机",-36,-33,433,-1,-2],
        ["GX80 滑台",145,-36,303,1,-17],["树莓派 5",-157,-105,118,-1,-42],
        ["三点调平",45,-32,358,1,-45,true]];
      else if(this.view==="optic") info=[["投影镜头",-12,0,372,-1,29],["树脂液面",-48,-50,surface,-1,-28]];
      else info=[["平台",-38,-35,surface,-1,30,true],["液面",72,26,surface,1,-20]];
    }
    this.labels=info.map(([name,x,y,z,side,dy,moving])=>{
      const el=document.createElement("div");el.className="anchor "+(side===1?"right":"left");
      const text=document.createElement("span");text.textContent=name;el.append(text);
      const line=document.createElement("i");el.append(line);this.hud.append(el);
      return {x,y,z,side,dy,moving,el,text,line};
    });
  }

  drawHud(){
    const {camera,holder}=this;
    const w=holder.clientWidth,h=holder.clientHeight;
    this.hud.hidden=!this.panels;
    for(const {x,y,z,side,dy,moving,el,text,line} of this.labels){
      const pt=v(x,y,z+(moving?(this.rig.carriage.position.z-surface):0)).project(camera);
      const px=(pt.x+1)*w/2,py=(1-pt.y)*h/2;
      const dx=side*(this.view==="cradle"?Math.min(w*.088,102):Math.min(w*.148,142));
      const ex=px+dx,ey=py+dy;
      const overflow=side===1?ex+text.offsetWidth+4>w-10:ex-text.offsetWidth-4<10;
      const excluded=pt.z>=1||pt.z<=-1||overflow||ey<54||ey>h-38||px<12||px>w-12||py<10||py>h-10;
      el.style.visibility=excluded?"hidden":"visible";
      el.style.transform="translate("+px+"px,"+py+"px)";
      text.style.transform="translate("+dx+"px,"+dy+"px) translate("+(side<0?"-100%":"0")+",-50%)";
      line.style.width=Math.hypot(dx,dy)+"px";
      line.style.transform="rotate("+Math.atan2(dy,dx)+"rad)";
    }
    const q=camera.quaternion.clone().invert();
    const ctx=this.axis.getContext("2d");
    ctx.clearRect(0,0,180,180);
    for(const [pt,color,s] of [[v(1,0,0),"#fb9075","X"],[v(0,1,0),"#82d9ad","Y"],[v(0,0,1),"#86bff9","Z"]]){
      pt.applyQuaternion(q);if(Math.hypot(pt.x,pt.y)<.18)continue;
      const x=90+pt.x*55,y=90-pt.y*55;
      ctx.beginPath();ctx.moveTo(90,90);ctx.lineTo(x,y);ctx.lineWidth=3;ctx.strokeStyle=color;ctx.stroke();
      ctx.fillStyle=color;ctx.font="bold 23px Arial";ctx.textAlign="center";ctx.textBaseline="middle";
      ctx.fillText(s,90+pt.x*73,90-pt.y*73);
    }
  }

  pose(state){
    if(!this.shape)return;
    const {cfg:c,idx}=this.shape, {mesh,rig,mask}=this;
    const studio=this.mode==="slice",demo=this.mode==="demo";
    const scale=studio?this.sampleScale:this.mm;
    const light=demo&&state.lit&&this.maskIndex===state.i;
    rig.light.visible=light;
    const z=(this.mode==="level"?0:state.z)*this.mm;
    rig.carriage.position.z=surface-z;
    rig.screw.rotation.z=z*Math.PI/2;
    rig.beam.scale.set(c.w*this.mm/2,c.d*this.mm/2,187);
    mesh.scale.setScalar(scale);
    mesh.position.z=studio?0:surface-z+.17;
    mesh.visible=!!idx.length&&(studio||(demo&&state.cured>0));
    const cut=studio&&this.slice;
    this.clipping.constant=studio?(cut?(state.i-.5)*c.h*scale:100000):mesh.position.z+state.cured*c.h*scale;
    if(this.cutline){
      this.cutline.visible=cut;
      this.cutline.position.z=(state.i-.5)*c.h;
    }
    mask.visible=light||(cut&&this.maskIndex===state.i);
    mask.position.z=studio?this.clipping.constant+.025:surface+.42;
    mask.scale.set(c.w*scale*(c.mx?-1:1),c.d*scale*(c.my?-1:1),1);
    mask.material.uniforms.color.value.set(studio?0xffb577:0x98dcff);
    this.cap.visible=demo&&state.cured>0&&this.maskIndex===state.i;
    this.cap.scale.copy(mask.scale);
    this.cap.position.z=mesh.position.z+state.cured*c.h*scale+.01;
    this.cap.material.uniforms.photo.value=state.cured===state.i?this.texture:this.priorTexture;
    this.dirty=true;
  }

  render(now){
    if(this.tween){
      const t=this.tween,f=Math.min(1,(now-t.start)/680);
      const mix=f*f*(3-2*f);
      this.camera.position.lerpVectors(t.from,t.dest,mix);
      this.control.target.lerpVectors(t.first,t.target,mix);
      this.dirty=true;
      if(f===1)this.tween=null;
    }
    this.control.update();
    if(this.dirty){
      this.renderer.render(this.scene,this.camera);
      this.drawHud();this.dirty=false;
    }
  }
}
