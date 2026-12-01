/* Jobiew v2.1 company design preview; no mock score or unreviewed-text handlers. */
(() => {
  'use strict';
  const dialog = document.getElementById('company-location-dialog');
  const opener = document.getElementById('company-location-button');
  const close = document.getElementById('map-dialog-close');
  if (!dialog || !opener || !close) return;
  opener.addEventListener('click', () => {
    if (typeof dialog.showModal === 'function') dialog.showModal();
    else dialog.setAttribute('open', '');
  });
  const hide = () => {
    if (typeof dialog.close === 'function') dialog.close();
    else dialog.removeAttribute('open');
    opener.focus();
  };
  close.addEventListener('click', hide);
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    hide();
  });
})();

/* Public scope chips mirror the supplied profile. Refresh both scopes to
   revalidate rights; preserve independent interview history controls. */
(() => {
 'use strict';
 if(document.body.dataset.profileInteractions!=='252')return;
 let controller,seq=0,applied=location.href;
 const status=document.getElementById('profile-scope-status');
 const announce=text=>{status.hidden=!text;status.textContent=text;};
 async function update(url,push=true){
  url=new URL(url,location.href);
  if(url.origin!==location.origin||url.pathname!==location.pathname)return;
  controller?.abort();controller=new AbortController();const id=++seq,signal=controller.signal;
  announce('در حال به‌روزرسانی حوزهٔ شغلی…');
  document.querySelector('.work-experience-section').setAttribute('aria-busy','true');
  try{
   const response=await fetch(url,{credentials:'same-origin',cache:'no-store',signal,headers:{'X-Requested-With':'XMLHttpRequest'}});
   if(!response.ok||new URL(response.url).origin!==location.origin)throw Error('response');
   const doc=new DOMParser().parseFromString(await response.text(),'text/html');
   if(doc.body.dataset.profileInteractions!=='252')throw Error('version');
   const selectors=['.company-scores-panel','.work-experience-section','.interview-experience-section'];
   const json='#proof-history-json-v241';
   if(Boolean(doc.querySelector(json))!==Boolean(document.querySelector(json)))throw Error('history configuration changed');
   if(doc.querySelector(json))selectors.push(json);
   if(!selectors.every(s=>doc.querySelector(s)&&document.querySelector(s)))throw Error('fragment');
   if(id!==seq)return;
   const controls=[...document.querySelectorAll('#history-controls-interview input')].map(e=>e.checked);
   selectors.forEach(s=>document.querySelector(s).replaceWith(document.importNode(doc.querySelector(s),true)));
   applied=url.href;if(push)history.pushState(null,'',url);
   document.dispatchEvent(new CustomEvent('jobiew:profile-scope-changed',{detail:{interviewChecks:controls}}));
   document.querySelector('.family-chips-v251 a[aria-current="true"]')?.focus({preventScroll:true});
   announce('');
  }catch(e){if(id===seq&&e.name!=='AbortError'){announce('به‌روزرسانی انجام نشد. اطلاعات قبلی حفظ شده‌اند.');if(!push)history.replaceState(null,'',applied);}}
  finally{if(id===seq)document.querySelector('.work-experience-section')?.removeAttribute('aria-busy');}
 }
 document.addEventListener('click',e=>{
  const link=e.target.closest('.family-chips-v251 a');
  if(link&&e.button===0&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.shiftKey){e.preventDefault();if(!link.hasAttribute('aria-current'))update(link.href);return;}
  if(!e.target.closest('.profile-axis-detail'))document.querySelectorAll('.profile-axis-detail[open]').forEach(x=>x.open=false);
 });
 document.addEventListener('toggle',e=>{if(e.target.matches?.('.profile-axis-detail[open]'))document.querySelectorAll('.profile-axis-detail[open]').forEach(x=>{if(x!==e.target)x.open=false;});},true);
 document.addEventListener('keydown',e=>{if(e.key==='Escape'){const opened=document.querySelector('.profile-axis-detail[open]');if(opened){opened.open=false;opened.querySelector('summary').focus();}}});
 window.addEventListener('popstate',()=>{if(new URL(applied).search!==location.search)update(location.href,false);});
})();
