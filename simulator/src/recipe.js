// Share settings with Python's SliceSettings schema. Physical machine files
// are never passed to the slicer: only a numeric optical/travel whitelist is used.
import {check,defaults,W,H} from "./card.js";

const map={
  layer_height_mm:"h",bottom_layers:"bottom",bottom_exposure_s:"first",exposure_s:"normal",
  build_width_mm:"w",build_depth_mm:"d",build_height_mm:"travel",lift_mm:"dip",
  lift_speed_mm_min:"down",retract_speed_mm_min:"up",settle_s:"pre",post_exposure_s:"post",
  mirror_x:"mx",mirror_y:"my",scale:"scale",
  rotation_x_deg:"rx",rotation_y_deg:"ry",rotation_z_deg:"rz",antialias:"aa"
};

export function recipe(settings,withPose=true){
  const obj={resolution_x:W,resolution_y:H};
  for(const [name,key] of Object.entries(map)){
    const reset=!withPose&&["rx","ry","rz","scale"].includes(key);
    const x=reset?defaults[key]:settings[key];
    obj[name]=key==="scale"?x/100:x;
  }
  return obj;
}

export function parseRecipe(obj,previous=defaults){
  if(!obj||typeof obj!=="object"||Array.isArray(obj)||
    obj.resolution_x!==W||obj.resolution_y!==H)throw Error("需要 1920 × 1080 的 FurDLP 参数文件");
  let c={...defaults};
  if(Object.hasOwn(obj,"backend")){
    if(obj.backend!=="pi5-rp1"||obj.hardware_confirmed!==true)
      throw Error("只从已标定的 Pi 5 机器配置提取尺寸");
    c={...previous,w:obj.build_width_mm,d:obj.build_depth_mm,travel:obj.max_z_mm};
    // Travel can be finer than a micron. Round down, never enlarge it.
    if(Number.isFinite(c.travel))c.travel=Math.floor(c.travel*1000)/1000;
  }else{
    for(const key of Object.keys(obj))
      if(!Object.hasOwn(map,key)&&!["resolution_x","resolution_y"].includes(key))
        throw Error("工艺文件含未知字段 "+key);
    for(const [name,key] of Object.entries(map)){
      if(!Object.hasOwn(obj,name))throw Error("工艺缺失字段 "+name);
      if(key==="scale"&&!Number.isFinite(obj[name]))throw Error("缩放比例无效");
      c[key]=key==="scale"?obj[name]*100:obj[name];
    }
  }
  for(const key of Object.keys(defaults)){
    if(typeof defaults[key]==="boolean" ? typeof c[key]!=="boolean" : !Number.isFinite(c[key]))
      throw Error("参数数值或类型无效 "+key);
  }
  if(!(c.scale>0)||![1,2,4].includes(c.aa))throw Error("缩放或抗锯齿倍率无效");
  check({...c,n:1});
  return c;
}
