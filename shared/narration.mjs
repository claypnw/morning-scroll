import './version.mjs';
import {VOICES, narratorFor} from './voices.mjs';

const MARK='[data-hearth-narrate]';
const EXCLUDE='[data-hearth-exclude],[data-hearth-private],[data-hn-ui],form,input,textarea,select,option,button,script,style,template,noscript,nav,header,footer,aside,[role="navigation"],[role="menu"],[role="dialog"],[hidden],[inert],[aria-hidden="true"],[contenteditable]:not([contenteditable="false"]),svg,canvas,iframe,video,audio';
const BLOCK='address,article,blockquote,dd,details,div,dl,dt,figcaption,h1,h2,h3,h4,h5,h6,li,main,ol,p,pre,section,summary,table,td,th,tr,ul';
const STANDING_HINT='Speech is generated on this device. A newly selected voice may take a moment to load.';
const EMPTY_HINT='Nothing to read on this page yet.';
const cleanText=t=>t.replace(/\r/g,'').replace(/[^\S\n]+/g,' ').replace(/ *\n */g,'\n').replace(/\n{2,}/g,'\n').trim();
function visible(el){
 if(!el||el.closest(EXCLUDE))return false;
 for(let x=el;x&&x.nodeType===1;x=x.parentElement){
  const cs=getComputedStyle(x);
  if(cs.display==='none'||cs.visibility==='hidden'||cs.visibility==='collapse'||cs.contentVisibility==='hidden'||Number(cs.opacity)===0)return false;
  if(x.tagName==='DETAILS'&&!x.open&&el!==x){const summary=x.querySelector(':scope > summary');if(!summary||!summary.contains(el))return false;}
 }
 return true;
}
function extract(el){
 if(!visible(el))return '';
 function walk(node){
  if(node.nodeType===3)return node.textContent;
  if(node.nodeType!==1||!visible(node))return '';
  if(node!==el&&node.matches(MARK)&&!node.hasAttribute('data-hearth-individual-only'))return ''; // child will be read separately
  if(node.tagName==='BR')return '\n';
  const result=[...node.childNodes].map(walk).join('');
  return node.matches(BLOCK)?'\n'+result+'\n':result;
 }
 return cleanText(walk(el));
}
export function splitNarration(text,limit=8000){
 const out=[];let rest=cleanText(text);
 while(rest.length>limit){
  let n=limit;
  const cut=rest.slice(0,limit).search(/(?:[.!?…](?:["'”’)]*)\s+|\n)(?![\s\S]*(?:[.!?…](?:["'”’)]*)\s+|\n))/u);
  if(cut>limit/2)n=cut+1;
  else{const s=rest.lastIndexOf(' ',limit);if(s>limit/2)n=s;}
  // avoid splitting Unicode surrogate pairs
  if(/[\uD800-\uDBFF]/.test(rest.charAt(n-1)))n--;
  out.push(rest.slice(0,n).trim());rest=rest.slice(n).trim();
 }
 if(rest)out.push(rest);return out;
}
function getTracks(read=false,only=null,scopeOnly=null){
 const seen=new Set();const tracks=[];
 for(const el of document.querySelectorAll(MARK)){
  if(only&&el!==only)continue;
  if(scopeOnly==='horoscope'&&(el.getAttribute('data-hearth-scope')!=='horoscope'||!el.closest('#hearth-horoscope')))continue;
  if(read&&!only&&el.hasAttribute('data-hearth-individual-only'))continue;
  const id=el.getAttribute('data-hearth-narrate')?.trim();
  if(!id||seen.has(id)||!visible(el))continue;
  // Dynamic allowlists need a synchronous check at selection time as well
  // as observer refresh. Missing or stale validation fails closed.
  if(el.hasAttribute('data-hearth-guard')){
   let permitted=false;
   document.dispatchEvent(new CustomEvent('hearth-narration-guard',{detail:Object.freeze({id,element:el,approve:()=>{permitted=true;}})}));
   if(!permitted)continue;
  }
  seen.add(id);
  let text='',providedTitle='',exact=el.hasAttribute('data-hearth-exact');
  if(el.hasAttribute('data-hearth-provider')){
    if(read){
      let accepted=false;
      const provide=value=>{if(accepted||!value||typeof value.text!=='string'||value.text.length>250000)return;accepted=true;text=cleanText(value.text);providedTitle=typeof value.title==='string'?value.title.slice(0,250):'';exact=exact||value.exact===true;};
      document.dispatchEvent(new CustomEvent('hearth-narration-request',{detail:Object.freeze({id,provide})}));
      if(!text)continue;
    }else text='[Approved local story]';
  }else{if(read){text=extract(el);if(!text)continue;}else text='[Approved reading section]';}
  const heading=el.querySelector('h1,h2,h3,h4,h5,h6,.title');
  // Adapter title attributes may be stale or derived from a hidden descendant.
  // For spoken text, only a current safe heading, explicit provider title, or
  // an author label corroborated by approved visible text can be prepended.
  const headingText=heading?extract(heading):'';
  const label=cleanText(el.getAttribute('data-hearth-title')||'');
  const verifiedLabel=read?(label&&text.toLowerCase().includes(label.toLowerCase())?label:''):(!heading?label:'');
  const title=cleanText(providedTitle||headingText||verifiedLabel||'Section '+(tracks.length+1));
  if(read&&!exact&&!text.toLowerCase().startsWith(title.toLowerCase()))text=title+'\n'+text;
  const scope=el.getAttribute('data-hearth-scope')==='horoscope'&&el.closest('#hearth-horoscope')?'horoscope':'';
  const requestedVoice=scope?el.getAttribute('data-hearth-voice'):'';
  const scopedVoice=requestedVoice&&Object.hasOwn(VOICES,requestedVoice)?requestedVoice:'';
  const requestedSpeed=Number(el.getAttribute('data-hearth-speed'));
  const scopedSpeed=scopedVoice&&Number.isFinite(requestedSpeed)&&requestedSpeed>=.85&&requestedSpeed<=1.1?requestedSpeed:1;
  tracks.push({id,title,el,text,parts:read?splitNarration(text):[],scope,scopedVoice,scopedSpeed});
 }
 return tracks;
}
// Visit keeping for the narrator (fix E, 2026-12-22): a narrator picked by
// hand is kept on this device so it follows the visitor across this site's
// pages, and a character's narrator — set from the character's sex and age
// band by the mapping in voices.mjs — is kept the same way, so the voice
// that stands with a character on one page stands with it on the next.
// A page announces its character either before this module runs, through
// window.hearthCharacterVoice, or at any later change by dispatching a
// 'hearth-narration-character' CustomEvent whose detail is {sex, ageGroup}
// or an explicit {voice} key from voices.mjs. Storage failures (private
// mode, disabled storage) leave the standing in-memory behavior unchanged.
const store={
 get(k){try{return window.localStorage.getItem(k);}catch{return null;}},
 set(k,v){try{window.localStorage.setItem(k,v);}catch{}}
};
function storedCharacter(){
 try{const v=JSON.parse(store.get('hearth-character-narrator')||'null');
 if(v&&Object.hasOwn(VOICES,v.voice))return {voice:v.voice,speed:(typeof v.speed==='number'&&v.speed>=0.85&&v.speed<=1.1)?v.speed:1};}catch{}
 return null;
}
const fmt=s=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');
const make=(tag,attrs={},content='')=>{const e=document.createElement(tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);e.textContent=content;return e;};
function boot(){
 if(document.querySelector('[data-hn-ui="toolbar"]'))return;
 let mount=document.querySelector('[data-hearth-player]'),created=false;
 if(!mount){mount=make('div',{'data-hearth-player':''});const top=document.querySelector('main')||document.body;top.prepend(mount);created=true;}
 const toolbar=make('section',{'data-hn-ui':'toolbar','class':'hn-toolbar','aria-label':'Listen to this page'});
 const title=make('strong',{'class':'hn-title'},'Listen to this page');
 const voiceLabel=make('label',{'class':'hn-voice-label'},'Narrator ');
 const voices=make('select',{'aria-label':'Choose narrator'});for(const [key,v] of Object.entries(VOICES))voices.append(make('option',{value:key},v.name+' — '+(v.accent==='uk'?'British':'American')+' '+v.gender));voices.value='hugh';voiceLabel.append(voices);
 const player=make('section',{'data-hn-ui':'player','class':'hn-player','aria-label':'Narration playback'});
 const mainControls=make('div',{'class':'hn-controls'});
 const now=make('p',{'class':'hn-now'},'Choose a section.');
 const panelLabel=make('label',{'class':'hn-voice-label hn-player-voice'},'Narrator ');
 const panelVoices=voices.cloneNode(true);panelVoices.setAttribute('aria-label','Player narrator');panelLabel.append(panelVoices);
 const icons={
   begin:'<rect x="5" y="11" width="5" height="26"/><polygon points="25,11 10,24 25,37"/><polygon points="41,11 26,24 41,37"/>',
   back:'<polygon points="23,7 9,20 23,33"/><polygon points="40,7 26,20 40,33"/><text x="24" y="45" font-size="11" font-weight="bold" text-anchor="middle">10</text>',
   play:'<polygon points="17,10 38,24 17,38"/>',
   pause:'<rect x="15" y="11" width="6.5" height="26"/><rect x="26.5" y="11" width="6.5" height="26"/>',
   forward:'<polygon points="8,7 22,20 8,33"/><polygon points="25,7 39,20 25,33"/><text x="24" y="45" font-size="11" font-weight="bold" text-anchor="middle">10</text>',
   next:'<polygon points="7,11 22,24 7,37"/><polygon points="23,11 38,24 23,37"/><rect x="39" y="11" width="5" height="26"/>',
   stop:'<rect x="12" y="12" width="24" height="24"/>'
 };
 function btn(name,icon,fn,aria=name){const b=make('button',{type:'button','class':'hn-control','aria-label':aria});const sym=make('span',{'class':'hn-symbol'});sym.innerHTML='<svg viewBox="0 0 48 48" aria-hidden="true" focusable="false" fill="currentColor">'+icons[icon]+'</svg>';b.append(sym,make('span',{'class':'hn-word'},name));b.addEventListener('click',fn);mainControls.append(b);return b;}
 const show=()=>player.classList.add('hn-open');const hide=()=>player.classList.remove('hn-open');
 let ctx,worker,src,srcAt=0,sourceBase=0,queue=[],ti=0,pi=0,request=0,epoch=0,voice='hugh',full=false,playing=false,complete=false,begun=false,first=0,loadAt=0,stalled=false,buffers=[],duration=0,pos=0;
 let trackCount=0,wholeCount=0,idleWorkerTimer,loadTimer;
 let speed=1,characterVoice='';
 const state=make('p',{'class':'hn-status','role':'status','aria-live':'polite'},'Choose a narrator, then select a section or listen to the whole page.');
 const detail=make('p',{'class':'hn-detail'},'No audio generated yet.');
 const hint=make('span',{'class':'hn-hint'},STANDING_HINT);
 function effectiveVoice(){return queue[ti]?.scopedVoice||voice;}
 function effectiveSpeed(){return queue[ti]?.scopedVoice?queue[ti].scopedSpeed:speed;}
 function displayVoice(){return VOICES[effectiveVoice()].name;}
 function elapsed(){return src?Math.min(duration,sourceBase+ctx.currentTime-srcAt):pos;}
 function refreshStatus(){
  allButton.disabled=!wholeCount;
  panelVoices.value=effectiveVoice();
  // The illustrated horoscope reader is fixed for this track. Other page
  // narration and the user's normal narrator preference remain unchanged.
  panelVoices.disabled=!!queue[ti]?.scopedVoice;
  // While no reading section stands on the page, the hint line carries the
  // reason instead of the standing hint (fix J, 2026-12-22): a page family
  // may supply its own wording through window.hearthEmptyHint (the hearth
  // adapter does for the Before the Hearth page); otherwise the generic
  // line stands. Once a section stands, the standing hint returns.
  hint.textContent=wholeCount?STANDING_HINT:((typeof window.hearthEmptyHint==='string'&&window.hearthEmptyHint)||EMPTY_HINT);
  resumeButton.disabled=playing||!queue.length;
  pauseButton.disabled=!playing;
  stopButton.disabled=!begun&&!queue.length;
  previousButton.disabled=!begun;
  backButton.disabled=!begun||duration===0;
  forwardButton.disabled=!begun||duration===0;
  nextButton.disabled=!begun||ti>=queue.length-1;
  if(queue[ti]){now.textContent=(full?'Section '+(ti+1)+' of '+queue.length+' — ':'')+queue[ti].title+(queue[ti].parts.length>1?' · Part '+(pi+1)+' of '+queue[ti].parts.length:'');detail.textContent=fmt(elapsed())+' of '+fmt(duration)+(complete?'':' (generating)');}
  else{now.textContent='Select a reading section.';detail.textContent=trackCount+' approved section'+(trackCount===1?'':'s')+' available.';}
 }
 function stopSource(){if(src){pos=elapsed();src.onended=null;try{src.stop()}catch{}src=null;}}
 function clearAudio(){stopSource();buffers=[];duration=0;pos=0;}
 function killWorker(){clearTimeout(idleWorkerTimer);clearTimeout(loadTimer);worker?.terminate();worker=null;request++;}
 // Load limit for one part (fix J, 2026-12-22): once a reading part is
 // posted to the worker, a status, chunk, or error must arrive within 30
 // seconds; each arrival re-arms the limit. A worker that never answers
 // ends in the standing error path instead of a silent wait.
 function armLoadTimer(){clearTimeout(loadTimer);loadTimer=setTimeout(()=>fail('The voice did not answer on this device.'),30000);}
 function stop(){epoch++;playing=false;begun=false;clearAudio();killWorker();complete=false;queue=[];ti=pi=0;state.textContent='Stopped.';refreshStatus();hide();}
 function fail(msg){epoch++;playing=false;begun=false;clearAudio();killWorker();complete=false;state.textContent='Narration unavailable: '+String(msg).slice(0,250);refreshStatus();}
 function finish(){playing=false;begun=false;pos=duration;buffers=[];clearTimeout(idleWorkerTimer);clearTimeout(loadTimer);idleWorkerTimer=setTimeout(killWorker,120000);state.textContent=full?'Finished reading the whole page. Select Play to replay.':'Finished reading this section. Select Play to replay.';refreshStatus();}
 function pump(){
  if(!playing||!ctx||src||!begun)return;
  const b=buffers.find(x=>x.start+x.buffer.duration>pos+.005);
  if(!b){
   if(complete){if(pi+1<queue[ti].parts.length)startPart(ti,pi+1);else if(full&&ti+1<queue.length)startPart(ti+1,0);else finish();}
   else if(!stalled){stalled=true;state.textContent='Preparing the next audio…';}
   return;
  }
  const s=ctx.createBufferSource();s.buffer=b.buffer;s.connect(ctx.destination);const off=Math.max(0,pos-b.start);srcAt=ctx.currentTime;sourceBase=b.start+off;src=s;
  s.onended=()=>{if(src!==s)return;src=null;pos=b.start+b.buffer.duration;pump();refreshStatus();};s.start(0,off);
  if(!first){first=Math.max(1,performance.now()-loadAt);state.textContent=displayVoice()+' · speaking locally · first audio '+(first/1000).toFixed(1)+' s';}
  else if(stalled)state.textContent=displayVoice()+' · speaking locally';
  stalled=false;
 }
 function getWorker(){
  const w=new Worker(new URL('./reader-worker.mjs',import.meta.url),{type:'module',credentials:'omit'});w.onmessage=({data:d})=>{
   if(worker!==w||d.id!==request||!begun)return;
   if(d.type==='status'){armLoadTimer();if(playing)state.textContent=d.message;}
   else if(d.type==='chunk'){
    if(!(d.wave instanceof Float32Array)||!d.wave.length||d.wave.length>24000*120||duration+d.wave.length/24000>1800){fail('Invalid audio chunk');return;}
    armLoadTimer();
    const b=ctx.createBuffer(1,d.wave.length,24000);b.copyToChannel(d.wave,0);buffers.push({start:duration,buffer:b});duration+=b.duration;pump();refreshStatus();
   }else if(d.type==='done'){clearTimeout(loadTimer);complete=true;pump();refreshStatus();}
   else if(d.type==='error')fail(d.message);
  };
  w.onerror=e=>{if(worker===w)fail(e.message||'Local worker could not start.');};return w;
 }
 function startPart(i,p){
  try{
   clearTimeout(idleWorkerTimer);
   if(!queue[i]?.parts[p]){finish();return;}
   if(worker&&!complete)killWorker();clearAudio();
   ti=i;pi=p;complete=false;first=0;loadAt=performance.now();stalled=false;playing=true;begun=true;request++;
   state.textContent='Preparing '+displayVoice()+' on this device…';refreshStatus();
   worker??=getWorker();worker.postMessage({type:'read',id:request,voice:effectiveVoice(),speed:effectiveSpeed(),text:queue[ti].parts[pi]});armLoadTimer();
  }catch(e){fail(e.message);}
 }
 async function start(tracks,readAll){
  if(!tracks.length){show();state.textContent='No approved visible reading sections found.';return;}
  show();
  const version=++epoch;clearAudio();if(worker&&!complete)killWorker();playing=false;begun=false;
  queue=tracks;full=readAll;ti=pi=0;refreshStatus();
  try{
   const C=window.AudioContext||window.webkitAudioContext;
   if(!C||!window.Worker||!window.crypto?.subtle)throw Error('This browser requires secure HTTPS and support for WebAudio and workers.');
   ctx??=new C();await ctx.resume();if(version!==epoch)return;startPart(0,0);
  }catch(e){if(version===epoch)fail(e.message);}
 }
 function resume(){if(!begun){if(queue.length)start(queue,full);return;}const version=epoch;ctx.resume().then(()=>{if(epoch!==version||!begun)return;playing=true;state.textContent=displayVoice()+' · resuming locally';pump();refreshStatus();}).catch(e=>{if(epoch===version)fail(e.message);});}
 function pause(){if(!begun)return;playing=false;stopSource();state.textContent='Paused. Select Play to resume.';refreshStatus();}
 function seek(n){if(!begun)return;stopSource();pos=Math.max(0,Math.min(duration,n));pump();refreshStatus();}
 const allButton=make('button',{type:'button','class':'hn-button','aria-label':'Listen to the whole page'},'Listen to the whole page');allButton.onclick=()=>start(getTracks(true),true);
 const previousButton=btn('Start of section or section before','begin',()=>{if(!begun)return;if(elapsed()<5&&pi===0&&ti>0)startPart(ti-1,0);else if(pi!==0)startPart(ti,0);else seek(0);});
 const backButton=btn('Back 10 seconds','back',()=>seek(elapsed()-10));
 const resumeButton=btn('Play','play',resume,'Play or resume');
 const pauseButton=btn('Pause','pause',pause);
 const forwardButton=btn('Forward 10 seconds','forward',()=>seek(elapsed()+10));
 const nextButton=btn('Next section','next',()=>begun&&ti<queue.length-1&&startPart(ti+1,0));
 const stopButton=btn('Stop','stop',stop);
 function choose(v){if(!Object.hasOwn(VOICES,v))return;voice=v;speed=1;store.set('hearth-narrator',v);voices.value=v;panelVoices.value=v;if(begun&&!queue[ti]?.scopedVoice){const wasPlaying=playing;startPart(ti,0);if(!wasPlaying)pause();}else if(!begun){state.textContent=VOICES[voice].name+' selected. The voice is generated on this device.';}refreshStatus();}
 voices.onchange=()=>choose(voices.value);panelVoices.onchange=()=>choose(panelVoices.value);
 // A character's narrator, from the mapping in voices.mjs. Applying it
 // restarts a reading in progress, exactly as a hand pick does; the same
 // announcement repeated (a page re-render) changes nothing.
 function setCharacter(detail){
  if(!detail||typeof detail!=='object')return;
  let pick=null;
  if(typeof detail.voice==='string'&&Object.hasOwn(VOICES,detail.voice))pick={voice:detail.voice,speed:(typeof detail.speed==='number'&&Number.isFinite(detail.speed))?Math.min(1.1,Math.max(0.85,detail.speed)):narratorFor(detail.sex,detail.ageGroup).speed};
  else if(detail.sex||detail.ageGroup){const n=narratorFor(detail.sex,detail.ageGroup);pick={voice:n.voice,speed:n.speed};}
  if(!pick||(pick.voice===characterVoice&&pick.voice===voice&&pick.speed===speed))return;
  characterVoice=pick.voice;voice=pick.voice;speed=pick.speed;
  store.set('hearth-character-narrator',JSON.stringify(pick));
  voices.value=pick.voice;panelVoices.value=pick.voice;
  if(begun&&!queue[ti]?.scopedVoice){const wasPlaying=playing;startPart(ti,0);if(!wasPlaying)pause();}
  else if(!begun) state.textContent=VOICES[voice].name+' — the voice that stands with this character — is selected. The voice is generated on this device.';refreshStatus();
 }
 document.addEventListener('hearth-narration-character',e=>setCharacter(e.detail));
 toolbar.append(title,voiceLabel,allButton,hint);mount.append(toolbar);player.append(mainControls,now,detail,panelLabel,state);document.body.append(player);
 const controls=new Map();
 // Guarded horoscope tracks fail closed if this scoped enhancement is absent.
 document.addEventListener('hearth-narration-guard',({detail})=>{
   const el=detail?.element;
   if(!el||typeof detail.approve!=='function'||!el.closest('#hearth-horoscope')||el.getAttribute('data-hearth-scope')!=='horoscope'||el.hasAttribute('data-hearth-provider'))return;
   if(!/^horoscope-(aries|taurus|gemini|cancer|leo|virgo|libra|scorpio|sagittarius|capricorn|aquarius|pisces|wandering-dragon)$/.test(detail.id))return;
   const voiceKey=el.getAttribute('data-hearth-voice');
   if(!Object.hasOwn(VOICES,voiceKey))return;
   detail.approve();
 });
 // The static scope control queues only the thirteen visible horoscope
 // tracks, in DOM order, without starting any other newspaper story.
 document.addEventListener('click',event=>{
   const button=event.target?.closest?.('button[data-hearth-read-scope="horoscope"]');
   if(!button||!button.closest('#hearth-horoscope')||button.disabled)return;
   const scoped=getTracks(true,null,'horoscope');
   if(scoped.length)start(scoped,true);
 });
 function refresh(){
  const tracks=getTracks();const active=new Set(tracks.map(t=>t.el));trackCount=tracks.length;wholeCount=tracks.filter(t=>!t.el.hasAttribute('data-hearth-individual-only')).length;
  for(const button of document.querySelectorAll('#hearth-horoscope button[data-hearth-read-scope="horoscope"]'))
   button.disabled=!tracks.some(t=>t.scope==='horoscope');
  for(const [el,control] of controls)if(!active.has(el)||!control.isConnected){control.remove();controls.delete(el);}
  for(const t of tracks){
   if(controls.has(t.el)){const button=controls.get(t.el).querySelector('button');button?.setAttribute('aria-label','Listen to '+t.title);if(t.scope==='horoscope'&&button)button.textContent='Read '+(t.el.getAttribute('data-hearth-title')||t.title);continue;}
   const inline=t.el.matches('span,p,h1,h2,h3,h4,h5,h6,dt,dd,a,em,strong,label');
   const wrap=make(inline?'span':'div',{'data-hn-ui':'section-control','class':'hn-section-control'+(inline?' hn-inline-control':'')});
   const b=make('button',{type:'button','class':'hn-button hn-section-button','aria-label':'Listen to '+t.title},t.scope==='horoscope'?'Read '+(t.el.getAttribute('data-hearth-title')||t.title):'Listen to this section');
   b.onclick=()=>{const item=getTracks(true,t.el)[0];if(item)start([item],false);};
   wrap.append(b);
   if(t.scope==='horoscope'&&t.el.querySelector(':scope > [data-hearth-control-slot], :scope > div > [data-hearth-control-slot]'))t.el.querySelector(':scope > [data-hearth-control-slot], :scope > div > [data-hearth-control-slot]').append(wrap);
   else if(t.el.matches('tr,thead,tbody,tfoot')){const cell=t.el.querySelector('td,th');if(!cell)continue;cell.prepend(wrap);}
   else if(t.el.matches('table,ul,ol,dl,a,label')){t.el.before(wrap);}
   else if(t.el.matches('img,br,hr,area,base,col,embed,link,meta,param,source,track,wbr'))continue;
   else t.el.prepend(wrap);
   controls.set(t.el,wrap);
  }
  refreshStatus();
 }
 // Standing narrator at first boot on a page tied to a character, and
 // the random default on every other page (Clay's design, 2026-12-22).
 // A character page — marked by window.hearthCharacterPage, set by the
 // Character Page itself and by the hearth adapter for its 'before'
 // family — follows the character rule: a character announced by the
 // page (window.hearthCharacterVoice, set before this module ran)
 // stands first; then the character kept from an earlier page of this
 // visit; then a narrator picked by hand on an earlier page; then the
 // Hugh default. Every page not tied to a character rolls its default
 // voice fresh at each load, picked at random from the whole voice
 // list: neither kept narrator is read there, the roll is never
 // stored, and a voice picked by hand on that page stands over the
 // roll while the page is read — the next load rolls again.
 const announced=window.hearthCharacterVoice;
 if(announced&&(announced.voice||announced.sex||announced.ageGroup))setCharacter(announced);
 else if(window.hearthCharacterPage===true){const kept=storedCharacter();if(kept){characterVoice=kept.voice;voice=kept.voice;speed=kept.speed;voices.value=voice;panelVoices.value=voice;}
 else{const pick=store.get('hearth-narrator');if(pick&&Object.hasOwn(VOICES,pick)){voice=pick;voices.value=pick;panelVoices.value=pick;}}}
 else{const keys=Object.keys(VOICES);voice=keys[Math.floor(Math.random()*keys.length)];speed=1;voices.value=voice;panelVoices.value=voice;}
 refresh();
 let pending=false;
 const observer=new MutationObserver(records=>{
  if(records.every(r=>r.target.nodeType===1&&r.target.closest('[data-hn-ui]')))return;
  if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;refresh();});}
 });
 observer.observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['data-hearth-narrate','data-hearth-title','data-hearth-provider','data-hearth-guard','data-hearth-individual-only','data-hearth-scope','data-hearth-voice','data-hearth-speed','data-hearth-exact','data-hearth-exclude','data-hearth-private','hidden','aria-hidden','inert','open','class','style']});
 document.addEventListener('hearth-narration-refresh',refresh);
 setInterval(()=>{if(begun)refreshStatus();},400);
 window.addEventListener('pagehide',()=>{stop();if(ctx){ctx.close().catch(()=>{});ctx=null;}});
}
if(typeof document!=='undefined'){if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot,{once:true});else boot();}
