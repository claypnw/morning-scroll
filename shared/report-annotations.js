/* Shared source selectors for report families. Runs only within reviewed family. */
(()=>{
 const family=document.documentElement.dataset.hearthReportFamily;
 const mark=(el,id,title)=>{if(el.dataset.hearthNarrate===id&&el.dataset.hearthTitle===title)return;el.dataset.hearthNarrate=id;el.dataset.hearthTitle=title;};
 const exclude=e=>{if(!e.hasAttribute('data-hearth-exclude'))e.setAttribute('data-hearth-exclude','')};
 const text=e=>e?.textContent.trim()||'';
 const dashboardAllow=new Set(['The Payson Morning Scroll','Yard & estate sales','AI community report','My Daily Review','Maker finds','The Gilded Pages','Filament sales']);
 const validDashboard=el=>!!el?.isConnected&&!el.closest('[data-hearth-private],[data-hearth-exclude],[hidden],[inert],[aria-hidden="true"]')&&
  (el.matches('#dash-body .card')&&dashboardAllow.has(text(el.querySelector('h3')))||el.matches('#dash-body .filament'));
 const unmark=el=>['data-hearth-narrate','data-hearth-title','data-hearth-guard','data-hearth-provider','data-hearth-exact'].forEach(a=>el.removeAttribute(a));
 function markDashboard(el,id,name){mark(el,id,name);if(!el.hasAttribute('data-hearth-guard'))el.setAttribute('data-hearth-guard','');}
 if(family==='morning')document.addEventListener('hearth-narration-guard',event=>{
  const d=event.detail;
  if(d?.id?.startsWith('dashboard-')&&validDashboard(d.element))d.approve();
 });
 const set=(sel,prefix,title,root=document)=>root.querySelectorAll(sel).forEach((el,i)=>mark(el,prefix+(i+1),title(el)||'Reading '+(i+1)));
 function apply(){
  if(family==='daily-review'){
    set('#reader-main article','daily-article-',e=>text(e.querySelector('h3')));
    set('#reader-main .nonews,#reader-main .about','daily-note-',e=>e.matches('.about')?'About this page':'No new stories');
  }else if(family==='muse-communities'){
    set('#reader-main section:not(#watching) .item','muse-item-',e=>text(e.querySelector('.title')));
    set('#reader-main section:not(#watching) .note','muse-note-',()=> 'Source note');
    document.querySelectorAll('.pick,.backtop,#watching').forEach(exclude);
  }else if(family==='yard-sales'){
    set('#sheet-main article.card','sale-',e=>text(e.querySelector('.title')));
    set('#sheet-main .empty-line','sales-note-',()=> 'Sale availability');
    document.querySelectorAll('#sheet-main .link').forEach(exclude);
  }else if(family==='morning'){
    // Admin-only data intentionally not read by default; card labels approved by Muse can be added to allowlist.
    // Unmark reused or moved cards when they cease to be approved. The
    // shared player also asks this allowlist synchronously at every click.
    document.querySelectorAll('[data-hearth-narrate^="dashboard-"]').forEach(el=>{if(!validDashboard(el))unmark(el);});
    document.querySelectorAll('#dash-body .card').forEach((el,i)=>{const name=text(el.querySelector('h3')); if(validDashboard(el))markDashboard(el,'dashboard-card-'+(i+1),name);});
    const f=document.querySelector('#dash-body .filament');if(f&&validDashboard(f))markDashboard(f,'dashboard-filament','Filament sales');
  }else if(family==='scroll-archive'){
    // Only the currently opened archive edition gets a track; scans are image-only.
    document.querySelectorAll('.edition-view .edition-sheet').forEach((el,i)=>{
      const h=el.querySelector('h1');if(!h)return;
      let p=el.querySelector('.archive-narration-summary');
      if(!p){p=document.createElement('p');p.className='archive-narration-summary';el.querySelector('.edition-heading')?.after(p);}
      const headline=text(h);const card=[...document.querySelectorAll('.issue-link')].find(c=>text(c.querySelector('.issue-title'))===headline);
      const teaser=text(card?.querySelector('.greeting'));
      const value=headline+(teaser?'. '+teaser:'');
      if(p.textContent!==value)p.textContent=value;
      if(p.isConnected){mark(p,'archive-summary-'+(i+1),'Edition summary — '+headline);p.dataset.hearthExact='';}
    });
    document.querySelectorAll('.page-gallery,.page-reader,.reader-label').forEach(exclude);
  }
  document.querySelectorAll('nav,footer,.menu-back,.mh-help-tab').forEach(exclude);
 }
 let scheduled=false;
 const root=document.body;
 new MutationObserver(records=>{
  if(!scheduled&&records.some(r=>!r.target.closest?.('[data-hn-ui]'))){scheduled=true;requestAnimationFrame(()=>{scheduled=false;apply()})}
 }).observe(root,{childList:true,characterData:true,subtree:true,attributes:true,attributeFilter:['class','hidden','inert','aria-hidden','data-hearth-private','data-hearth-exclude']});
 apply();
})();
