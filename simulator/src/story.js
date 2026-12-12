// Each cue maps to actual animation state. No pre-rendered masks or image warping.
export const shots=[
  [0,"demo","full","树莓派 5 独立控制","机身可直接切片，也能从 U 盘导入任务。树莓派独立控制滑台、光机和触控屏。",-.17,.18],
  [5.5,"slice","model","从三维模型到每层曝光图","沿高度取截面，保留通孔与独立轮廓。所有图案和运动参数写入同一个 FDP 文件。",-.32,.56],
  [12,"level","level","在液面上方调平","测量平台三点，把倾斜量换算到干区调节座。光机有独立的手摇升降和角度微调。",-.09,.12],
  [18,"level","home","先找机械原点，再对准液面","快寻、退让、慢速复探，最后按实测偏移下行。没有开关时可在机身点动定位。",-.11,.11],
  [24,"demo","rail","平台下沉，再回到目标层位","步进滑台带着成型平台浸入树脂。下沉与回位分开设速，移动期间光源关闭。",-.17,.15],
  [29,"demo","optic","等待树脂流平","平台静止后，树莓派在黑场下将原生图案送往 HDMI，等待画面稳定。",.13,-.22],
  [34,"demo","plate","在树脂表面曝光","蓝光按当前截面照射。曝光结束后关灯、黑屏，再准备下一层。",-.21,.20],
  [40,"demo","full","重复循环，逐层成型","这里依次抽取不同层的曝光瞬间。随着平台下沉，模型向上生长，成像面始终在液面。",.40,-.16],
];
export const total=46;
export function storyAt(t,cycle,home){
  const k=Math.max(0,shots.findLastIndex(s=>s[0]<=t));
  const [start,page,view,title,subtitle,from,to]=shots[k];
  const f=Math.max(0,Math.min(1,(t-start)/((shots[k+1]?.[0]??total)-start)));
  const ease=f*f*(3-2*f);
  const layer=Math.max(1,Math.round(cycle.c.n*.41));
  let moment=cycle.time(layer,4,.2+.6*f);
  if(k===1)moment=cycle.time(1+Math.round((cycle.c.n-1)*ease),4,.5);
  if(k===3)moment=home.total*f;
  if(k===4)moment=cycle.time(layer,0)+(cycle.time(layer,2)-cycle.time(layer,0))*f;
  if(k===5)moment=cycle.time(layer,2)+(cycle.time(layer,4)-cycle.time(layer,2))*Math.min(f,.999);
  if(k===6)moment=cycle.time(layer,4)+cycle.spansFor(layer)[4]*Math.min(f*1.12,1);
  if(k===7)moment=cycle.time(1+Math.round((cycle.c.n-1)*(.41+.59*ease)),4,.5);
  return {k,page,view,title,subtitle,moment,angle:from+(to-from)*ease,cut:k===1&&f>.22&&f<.93};
}
