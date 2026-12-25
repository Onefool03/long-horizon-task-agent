'use strict';
const $ = id => document.getElementById(id);
const root = document.documentElement, web = window.chrome.webview;
const send = (key, value='') => web.postMessage('dg1:'+key+':'+value);
const set = (key, value) => {
  if (['theme','blur','transmission','solid','scene','pin'].includes(key))
    send(key, typeof value==='boolean' ? Number(value) : value);
};
let current, blurDrag=false, sceneTimeout, frame=0;
const glass = Object.freeze({
  get state(){return current},
  set, window(action){if(['min','max','close'].includes(action))send(action)},
  settings(){if(!$('panel').open){$('panel').showModal();$('gear').setAttribute('aria-expanded','true')}}
});
Object.defineProperty(window,'DesktopGlass',{value:glass});
function syncScene(n,preview){
  const soft=$('soft');
  clearTimeout(sceneTimeout);
  if($('scenery').hidden)return;
  if(preview){
    soft.style.opacity=Math.min(1,n/42);
    sceneTimeout=setTimeout(()=>syncScene(+$('blur').value,false),blurDrag?950:105);
  }else{
    soft.style.filter='blur('+n+'px)';
    soft.style.opacity=Number(n>0);
  }
}
function apply(state){
  if(!state || state.v!==1)return;
  const first=!current;
  current=Object.freeze(state);
  const flat=state.material==='solid';
  root.dataset.dgTheme=state.theme;root.dataset.dgMaterial=state.material;
  root.dataset.dgReduce=state.reduce;root.dataset.max=state.max;
  root.style.setProperty('--dg-transmission',state.transmission);
  $('title').textContent=document.title=state.title;
  $('theme').value=state.preference;
  $('solid').checked=flat;$('solid').disabled=state.forceSolid;
  $('sceneRow').hidden=!state.sceneUrl;$('scene').checked=state.scene;$('scene').disabled=flat;
  $('pin').setAttribute('aria-pressed',state.pin);
  $('max').title=state.max?'还原':'最大化';$('max').setAttribute('aria-label',$('max').title);
  $('transmission').disabled=flat;$('transmission').value=state.transmission;
  $('tx').value=state.transmission+'%';
  $('blur').disabled=flat || (!state.scene && state.engine!=='composition');
  if(!blurDrag){$('blur').value=state.blur;$('px').value=state.blur+' px'}
  $('engine').textContent=state.forceSolid?'系统限制 · 已使用实底':flat?'实底 · 已关闭透光':state.scene?'内置衬景 · 仅显示自带图片':
    state.engine==='acrylic'?'系统 Acrylic · 模糊由系统调节':'真实桌面 · 系统实时合成';
  if(first){
    if(state.sceneUrl)$('photo').src=$('soft').src=state.sceneUrl;
    // 受限适配：壳只承载本机 FastAPI 页面，其余外部来源仍由宿主拒绝。
    $('app').src='http://127.0.0.1:8000/?shell=glass';
    sendUiClear();
  }
  $('scenery').hidden=flat||!state.scene;
  if(!blurDrag)syncScene(state.blur,false);
  window.dispatchEvent(new CustomEvent('desktopglasschange',{detail:state}));
}
web.addEventListener('message',e=>apply(e.data));
// 界面清透度：0 = 原材质，100 = 最清透；只调节应用玻璃本体的透明度，不改变窗口系统合成。
const uiAlpha=$('uialpha');
function sendUiClear(){
  if(!uiAlpha)return;
  $('uia').value=uiAlpha.value+'%';
  try{$('app').contentWindow.postMessage({type:'dg-ui-alpha',value:(+uiAlpha.value)/100},'http://127.0.0.1:8000');}catch(_){}
}
try{const saved=localStorage.getItem('dg-ui-clear');if(saved!==null&&uiAlpha)uiAlpha.value=saved;}catch(_){}
if(uiAlpha){
  uiAlpha.addEventListener('input',()=>{sendUiClear();try{localStorage.setItem('dg-ui-clear',uiAlpha.value);}catch(_){}});
  $('app').addEventListener('load',sendUiClear);
}
for(const svg of document.querySelectorAll('svg'))svg.setAttribute('viewBox','0 0 24 24');
for(const id of ['min','max','close'])$(id).onclick=()=>glass.window(id);
$('pin').onclick=()=>set('pin',!current.pin);
$('gear').onclick=()=>glass.settings();
$('done').onclick=()=>$('panel').close();
$('panel').onclose=()=>{$('gear').setAttribute('aria-expanded','false');$('gear').focus({preventScroll:true})};
$('panel').addEventListener('click',e=>{
  const r=$('panel').getBoundingClientRect();
  if(e.target===$('panel')&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))$('panel').close();
});
$('theme').onchange=e=>set('theme',e.target.value);
for(const id of ['scene','solid'])$(id).onchange=e=>set(id,e.target.checked);
$('transmission').oninput=e=>set('transmission',+e.target.value);
$('blur').onpointerdown=()=>{
  blurDrag=true;send('drag',1);
  if(current.scene){$('soft').style.filter='blur(32px)';syncScene(+$('blur').value,true)}
};
function flush(){
  cancelAnimationFrame(frame);frame=0;set('blur',+$('blur').value);
}
$('blur').oninput=e=>{
  $('px').value=e.target.value+' px';syncScene(+e.target.value,true);
  if(!frame)frame=requestAnimationFrame(flush);
};
function release(){
  if(!blurDrag)return;
  blurDrag=false;if(frame)flush();send('drag',0);
}
for(const event of ['pointerup','pointercancel','blur'])window.addEventListener(event,release);
$('blur').addEventListener('lostpointercapture',release);
// Hit codes are contiguous HTLEFT..HTBOTTOMRIGHT. The title is a native non-client drag region.
['w','e','n','nw','ne','s','sw','se'].forEach((dir,i)=>{
  const el=document.createElement('div');el.className='resize';el.style.cursor=dir+'-resize';
  const x=dir.includes('w')?'left':dir.includes('e')?'right':'',y=dir.includes('n')?'top':dir.includes('s')?'bottom':'';
  if(x){el.style[x]='0';el.style.width=y?'10px':'6px'}else el.style.left=el.style.right='10px';
  if(y){el.style[y]='0';el.style.height=x?'10px':'6px'}else el.style.top=el.style.bottom='10px';
  el.onpointerdown=e=>{if(e.isPrimary && e.button===0){e.preventDefault();send('edge',10+i)}};
  document.body.append(el);
});
send('ready');
