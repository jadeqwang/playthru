/* abswitch.js - robust A/B/C video switching for file:// review pages. Plain script, no modules.
   window.ABSwitch.create({stage, version}) -> controller (see README.md). */
(function(){
'use strict';
function create(opts){
  opts=opts||{};
  var stage=opts.stage, ver=String(opts.version||Date.now());
  var items=[]; // {el,label}
  var cur=null, tok=0, pend=null, onchange=opts.onchange||function(){};
  if(getComputedStyle(stage).position==='static')stage.style.position='relative';
  var lab=document.createElement('div');
  lab.setAttribute('aria-live','polite');
  lab.style.cssText='position:absolute;left:8px;top:8px;z-index:50;pointer-events:none;padding:3px 8px;'+
    'font:600 13px/1.3 system-ui,sans-serif;color:#16130a;background:#f2c230;border-radius:2px;opacity:.92';
  stage.appendChild(lab);

  function bust(src){return src+(src.indexOf('?')<0?'?':'&')+'v='+encodeURIComponent(ver);}
  function hide(el){el.removeAttribute('hidden');el.style.cssText+=';position:absolute;inset:0;width:100%;height:100%;visibility:hidden;opacity:0;pointer-events:none;z-index:0';}
  function showEl(el){el.style.visibility='visible';el.style.opacity='1';el.style.pointerEvents='auto';el.style.zIndex='1';}
  function find(el){for(var i=0;i<items.length;i++)if(items[i].el===el)return items[i];}

  function add(el,label){
    var s=el.getAttribute('src');
    if(s&&s.indexOf('v='+encodeURIComponent(ver))<0){el.preload='auto';el.setAttribute('src',bust(s));}
    el.preload='auto';el.playsInline=true;
    if(el.parentNode!==stage)stage.appendChild(el);
    hide(el);items.push({el:el,label:label||el.id||s});
    el.load&&el.load();
    return el;
  }
  function wait(el,evs,ok,ms){
    return new Promise(function(res){
      if(ok()){res();return;}
      var done=false;
      function fin(){if(done)return;done=true;clearTimeout(tm);evs.forEach(function(e){el.removeEventListener(e,chk);});res();}
      function chk(){if(ok())fin();}
      var tm=setTimeout(fin,ms);
      evs.forEach(function(e){el.addEventListener(e,chk);});
    });
  }
  function setCur(el){
    cur=el;var it=find(el);
    lab.textContent='SHOWING: '+(it?it.label:'?');
    onchange(el,it&&it.label);
  }
  function start(el){ // first visible video
    items.forEach(function(i){hide(i.el);});
    showEl(el);setCur(el);
  }
  // opts: time (seconds in target), play (bool), keep (default true: keep playhead of the current video)
  function sw(to,o){
    o=o||{};
    if(!pend){
      if(to===cur&&o.time==null&&o.play==null)return Promise.resolve();
      pend={t:cur.currentTime,playing:!cur.paused,rate:cur.playbackRate};
      cur.pause();
    }
    if(o.keep===false)pend.t=0;
    if(o.time!=null)pend.t=o.time;
    if(o.play!=null)pend.playing=o.play;
    var my=++tok;
    return (async function(){
      await wait(to,['loadedmetadata','loadeddata'],function(){return to.readyState>=1;},8000);
      if(my!==tok)return;
      var t=pend.t;if(isFinite(to.duration))t=Math.min(Math.max(0,t),Math.max(0,to.duration-0.05));
      to.playbackRate=pend.rate;
      if(Math.abs(to.currentTime-t)>0.001){
        var seeked=new Promise(function(r){to.addEventListener('seeked',r,{once:true});});
        to.currentTime=t;
        await Promise.race([seeked,new Promise(function(r){setTimeout(r,1500);})]);
        if(my!==tok)return;
      }
      await wait(to,['canplay','loadeddata','seeked'],function(){return to.readyState>=2;},1000);
      if(my!==tok)return;
      var from=cur,playing=pend.playing;pend=null;
      showEl(to);
      if(from!==to){from.pause();hide(from);}
      setCur(to);
      if(playing)to.play().catch(function(){});
    })();
  }
  function jump(t){return sw(cur,{time:t,play:true});}
  function toggle(){var v=pend?(pend.playing=!pend.playing):null;if(v!==null)return;cur.paused?cur.play().catch(function(){}):cur.pause();}
  function bindKeys(onV){
    document.addEventListener('keydown',function(e){
      if(e.repeat||e.ctrlKey||e.metaKey||e.altKey)return;
      var tg=e.target&&e.target.tagName;
      if(tg==='INPUT'||tg==='TEXTAREA'||tg==='SELECT')return;
      if(e.key==='v'||e.key==='V'){e.preventDefault();onV&&onV();}
      else if(e.key===' '&&tg!=='BUTTON'&&tg!=='VIDEO'){e.preventDefault();toggle();}
    });
  }
  return {add:add,start:start,show:sw,jump:jump,toggle:toggle,bindKeys:bindKeys,
    get cur(){return cur;},get busy(){return !!pend;},label:lab,
    set onchange(f){onchange=f;}};
}
window.ABSwitch={create:create};
})();
