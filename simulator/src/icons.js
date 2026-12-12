const paths={
  layers:"M2 7 12 2l10 5-10 5z M2 12l10 5 10-5M2 17l10 5 10-5",
  cube:"M3 7 12 2l9 5v10l-9 5-9-5z M3 7l9 5 9-5M12 12v10M7.5 4.5l9 5",
  tune:"M3 6h3m5 0h10M3 18h10m5 0h3M9 3a3 3 0 1 1 0 6 3 3 0 0 1 0-6m6 12a3 3 0 1 1 0 6 3 3 0 0 1 0-6",
  folder:"M3 19h16l3-11H6L3 19zm0 0V5a1 1 0 0 1 1-1h6l2 2h7v2",
  help:"M22 12A10 10 0 1 1 2 12a10 10 0 0 1 20 0zM9 9a3 3 0 1 1 4.1 2.85A2 2 0 0 0 12 14M12 17h.01",
  home:"M3 10 12 2l9 8v11h-6v-7H9v7H3z",
  label:"M21 13 13 21 3 11V3h8zM7 7h1M17 3h4v4",
  cut:"M3 13 12 8l9 5-9 5zM5 8V4h4M15 4h4v4m-14 9v4h4m6 0h4v-4",
  orbit:"M3 9C-1 19 23 20 22 12c-.1-2-3-4-6-5M4 5 3 9l4 1M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16z",
  expand:"M3 9V3h6M15 3h6v6M21 15v6h-6M9 21H3v-6",
  mouse:"M5 9a7 7 0 0 1 14 0v6a7 7 0 0 1-14 0zM12 6v4",
  stop:"M7.5 2h9L22 7.5v9L16.5 22h-9L2 16.5v-9zM12 7v6m0 3.5h.01",
  restart:"M4 12a8 8 0 1 0 2-5.5L3 9M3 3v6h6",
  play:"M6 3.75a1 1 0 0 1 1.5-.86l13 8.2a1 1 0 0 1 0 1.82l-13 8.2A1 1 0 0 1 6 20z",
  pause:"M6 4h4v16H6zM14 4h4v16h-4z",
  camera:"M3 6h11v12H3zM14 10l7-4v12l-7-4z",
  download:"M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5",
  fit:"M4 4l6 6m4 4 6 6m0-16-6 6m-4 4-6 6M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5",
  arrow:"M3 12h17m-6-6 6 6-6 6",left:"M15 5l-7 7 7 7",right:"M9 5l7 7-7 7",
  file:"M5 2h9l5 5v15H5zM14 2v6h5M9 13h6m-6 4h4",
  x:"M5 5l14 14M19 5 5 19"
};
export function icon(name,size=18){
  const filled=name==="play"||name==="pause";
  return '<svg width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="'+(filled?"currentColor":"none")+
    '" stroke="currentColor" stroke-width="'+(filled?".5":"1.7")+'" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[name]+'"/></svg>';
}
export function renderIcons(){
  for(const el of document.querySelectorAll("[data-icon]"))el.innerHTML=icon(el.dataset.icon,el.dataset.icon==="mouse"?15:18);
}
