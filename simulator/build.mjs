import fs from "node:fs/promises";
import {build} from "esbuild";

const movie=process.argv.includes("--movie");
const bundle=async input=>{
  const {outputFiles:[file]}=await build({
    entryPoints:["src/"+input+".js"],format:"iife",platform:"browser",target:"es2022",
    define:{RECORD_FRAMES:String(movie)},bundle:true,write:false,legalComments:"none",minify:true,charset:"utf8"
  });
  return file.text.replaceAll(/<\/script/gi,"<\\/script");
};
const [html,style,worker,app,license]=await Promise.all([
  fs.readFile("index.html","utf8"),fs.readFile("theme.css","utf8"),bundle("work"),bundle("app"),
  fs.readFile("node_modules/three/LICENSE","utf8")
]);
const text=html.replace("/*THEME*/",()=>style).replace("/*WORKER*/",()=>worker)
  .replace("/*APP*/",()=>"/* Three.js\n"+license+"*/\n"+app);
if(movie)await fs.mkdir("../build",{recursive:true});
await fs.writeFile(movie?"../build/capture.html":"../FurDLP-Studio.html",text);
console.log("Standalone FurDLP-Studio.html • "+(Buffer.byteLength(text)/1024).toFixed(1)+" KiB");
