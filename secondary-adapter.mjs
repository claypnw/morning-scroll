/* Reviewed secondary-page adapter; install alongside ../shared or change module href during local patch.
   Only approved display elements are marked. This module makes no network requests.
   No automation, form submission, preference, recording or legacy voice handlers are changed. */
const route=document.documentElement.dataset.hearthSecondary;
const rules={
 ledger:{roots:'#ledger-content > .masthead,#ledger-content > .edition-note,#ledger-content > .section,#ledger-content > .meeting,#ledger-content > .item,#ledger-content > .notice,#ledger-content > .listing,#ledger-content > .entry',mount:'#ledger-content',prefix:'ledger'},
 maker:{roots:'#reader-main > section.card',mount:'.wrap',prefix:'maker'},
 motorhome:{roots:'#grid-payson > .card,#grid-near > .card,#grid-far > .card,#grid-gone > .card',exclude:'#grid-shortlist,#grid-notforme,.choice-btn,.controls,.perm-note',mount:'.wrap',prefix:'rv'},
 'black-friday':{group:'main',prefix:'deals'},
 'archive-process':{roots:'.wrap > .card',mount:'.wrap',prefix:'archive'},
 'daily-sources':{roots:'.paper > section',mount:'.paper',prefix:'sources'},
 'ledger-help':{group:'body',prefix:'ledger-help'},
 'maker-help':{group:'body',prefix:'maker-help'},
 'motorhome-help':{group:'body',prefix:'motorhome-help'},
 flow:{svg:'#chart',mount:'#wrap',prefix:'flow'},
 product:{help:['Product search','Choose search words, location, and stores. Use the page’s own controls to run or schedule a search. The narration does not read your entries or run searches.']},
 channels:{help:['YouTube channels and X handles','Use the page’s own controls to add or remove sources. Narration reads this help only, not your lists or controls.']},
 hourly:{help:['Hourly status report','This page reports activity at scheduled times. Narration reads this help only and does not read private status values.']},
 supplements:{help:['Supplement report','This is a personal supplement report. Narration reads this help only, not personal health information or inventory.']},
 tickets:{help:['Open tickets','This page shows open work and questions. Narration reads this help only, not ticket contents or identities.']},
 status:{help:['Work status','This page shows current work. Narration reads this help only and does not change the work or read private values.']},
 callsheet:{help:['Healthcare call sheet','This is a working call sheet. Narration reads this help only and does not read contact notes or private records.']},
 effortlog:{help:['Effort log','This is an operational effort log. Narration reads this help only and does not read private activity details.']}
};
const cfg=rules[route];if(!cfg)throw Error('Unknown reviewed secondary route');
let seq=0; const ids=new WeakMap();
const dynamicallyApproved=node=>!!node?.isConnected&&!!cfg.roots&&node.matches(cfg.roots)&&!node.closest('[data-hearth-private],[data-hearth-exclude],[hidden],[inert],[aria-hidden="true"]');
if(cfg.roots)document.addEventListener('hearth-narration-guard',event=>{
 const d=event.detail;if(d?.element&&ids.get(d.element)===d.id&&dynamicallyApproved(d.element))d.approve();
});
function unmark(node){for(const a of ['data-hearth-narrate','data-hearth-title','data-hearth-guard'])node.removeAttribute(a);}
function make(tag,txt){const node=document.createElement(tag);node.textContent=txt;return node;}
function mark(node,prefix){
 if(!node||node.closest('[data-hearth-private],[data-hearth-exclude]'))return;
 if(!ids.has(node))ids.set(node,prefix+'-'+(++seq));
 const id=ids.get(node); if(node.dataset.hearthNarrate!==id)node.dataset.hearthNarrate=id; if(cfg.roots&&!node.hasAttribute('data-hearth-guard'))node.setAttribute('data-hearth-guard','');
 const h=node.matches('h1,h2,h3,h4')?node:node.querySelector('h1,h2,h3,h4');
 if(h){const t=h.textContent.trim();if(t&&node.dataset.hearthTitle!==t)node.dataset.hearthTitle=t;}
}
function addMount(el){if(!document.querySelector('[data-hearth-player]')){const m=make('div','');m.dataset.hearthPlayer='';el.prepend(m);}}
function grouped(){
 const parent=document.querySelector(cfg.group);if(!parent||parent.dataset.hnGrouped)return;
 parent.dataset.hnGrouped='1';let item=null;
 for(const child of [...parent.children]){
  if(child.matches('script,style,link,nav,header,footer,[data-hn-ui],[data-hearth-player],a.menu-back,a.mh-help-tab,.foot'))continue;
  if(child.tagName==='H2'){item=document.createElement('section');parent.insertBefore(item,child);item.append(child);mark(item,cfg.prefix);}
  else if(item)item.append(child);
  else if(child.matches('.summary'))mark(child,cfg.prefix);
 }addMount(parent);
}
function flow(){
 const svg=document.querySelector(cfg.svg);if(!svg||document.getElementById('hn-flow-transcript'))return;
 // Source uses real SVG text elements. Mirror those accessible labels as ordinary
 // text after the original chart; do not change artwork, zoom or controls.
 const section=make('section','');section.id='hn-flow-transcript';section.append(make('h2','Process flow — accessible text'));
 const list=make('ol','');
 for(const text of svg.querySelectorAll('text')){
  const line=text.textContent.replace(/\s+/g,' ').trim();
  if(line)list.append(make('li',line));
 }section.append(list);svg.parentElement.after(section);mark(section,cfg.prefix);addMount(section);
}
function scan(){
 if(cfg.help)return;
 if(cfg.exclude)for(const e of document.querySelectorAll(cfg.exclude))if(!e.hasAttribute('data-hearth-private'))e.dataset.hearthPrivate='';
 if(cfg.group)grouped();
 else if(cfg.svg)flow();
 else{
  for(const e of document.querySelectorAll('[data-hearth-guard]'))if(ids.has(e)&&!dynamicallyApproved(e))unmark(e);
  for(const e of document.querySelectorAll(cfg.roots))if(dynamicallyApproved(e))mark(e,cfg.prefix);
  const m=document.querySelector(cfg.mount);if(m)addMount(m);
 }
}
if(cfg.help){
 // These exact pages are private-sensitive. Explicitly mark their original UI
 // private, without inspecting/inputting/exporting any current record values.
 for(const child of [...document.body.children])if(!['SCRIPT','STYLE','LINK'].includes(child.tagName))child.dataset.hearthPrivate='';
 const help=make('section','');help.id='hn-safe-help';
 help.append(make('h2',cfg.help[0]),make('p',cfg.help[1]));
 document.body.prepend(help);mark(help,'help');addMount(help);
}else{
 scan();let pending=false;
 new MutationObserver(records=>{
  if(records.every(r=>r.target.nodeType===1&&r.target.closest('[data-hn-ui]')))return;
  if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;scan();});}
 }).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['class','hidden','inert','aria-hidden','data-hearth-private','data-hearth-exclude']});
}
await import('./shared/narration.mjs');
