// Single source of truth for the Hearth narration release (not the host app's own version).
// Muse: change only this constant after release approval, then rerun checks and regenerate manifests.
export const HEARTH_VOICE_VERSION = 'v3.0.0';

function installVersionFooter(){
  if(!document.body)return;
  let label=document.querySelector('[data-hearth-version-label]');
  if(!label){
    label=document.createElement('footer');
    label.className='hn-release-version';
    label.setAttribute('data-hearth-version-label','');
    label.setAttribute('data-hearth-exclude','');
    label.setAttribute('aria-label','Hearth release version');
  }
  let badge=label.querySelector('.hn-release-badge');
  if(!badge){badge=document.createElement('span');badge.className='hn-release-badge';label.replaceChildren(badge);}
  badge.textContent='Hearth release '+HEARTH_VOICE_VERSION;
  // Keep the version last in normal page flow, not positioned over the content.
  // If a dynamic page rerenders/replaces its body children, restore this one label.
  function place(){
    const slot=document.querySelector('[data-hearth-version-slot]')||document.body;
    if(label.parentElement!==slot||slot.lastElementChild!==label)slot.append(label);
  }
  place();
  const observer=new MutationObserver(()=>place());
  observer.observe(document.body,{childList:true,subtree:true});
}
if(typeof document!=='undefined'){
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',installVersionFooter,{once:true});
  else installVersionFooter();
}
