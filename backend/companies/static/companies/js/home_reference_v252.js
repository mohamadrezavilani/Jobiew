/* V252: the original reference interactions, backed by server-authoritative
   released data and verified locations. No synthetic scores or client filtering
   of a paginated subset. All result changes use an abortable same-origin GET. */
(() => {
'use strict';
const $ = id => document.getElementById(id);
const body = document.body, ns = 'http://www.w3.org/2000/svg';
const compact = matchMedia('(max-width:650px)');
const popup = $('radarpopup'), message = $('discovery-status');
let data, rows = new Map(), markers = new Map(), map, mapLoading, mapLoaded=false;
let requestController, sequence=0, searchTimer, selectedId=null, owner=null, pinned=false;
let drawerState=null, drag=-1, appliedUrl=location.href, demoTimer=null;
const modeStates=new Map();
const fa=n=>String(n).replace(/[0-9]/g,x=>'۰۱۲۳۴۵۶۷۸۹'[+x]).replace('.', '٫');
const svg=(tag,attrs,parent)=>{const e=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,String(v));parent.append(e);return e;};
const point=(i,r,cx,cy)=>{const a=(-90+i*60)*Math.PI/180;return [cx+Math.cos(a)*r,cy+Math.sin(a)*r];};
function wrap(el,label,limit=16){
 const lines=[];let line='';for(const word of label.split(' ')){if(line&&(line+' '+word).length>limit){lines.push(line);line=word;}else line+=(line?' ':'')+word;}if(line)lines.push(line);
 lines.forEach((s,i)=>svg('tspan',{x:el.getAttribute('x'),dy:i?16:0},el).textContent=s);
}
function closePreview(){popup.hidden=true;owner=null;pinned=false;}
function closeTransientPreview(){if(!pinned)closePreview();}
function announce(text){message.textContent=text;message.hidden=!text;}
function readPayload(){data=JSON.parse($('home-discovery-v252').textContent);rows=new Map([...document.querySelectorAll('#list article.company')].map(r=>[r.dataset.companyId,r]));renderMiniRadars();}
function renderMiniRadars(){
 data.cards.forEach((card,index)=>{
  const chart=rows.get(card.id)?.querySelector('.radartrigger[data-source="ai"] svg');if(!chart)return;
  const axes=card.ai.axes,pos=(i,v)=>point(i,32*v/10,40,40);
  chart.replaceChildren();chart.setAttribute('viewBox','0 0 80 80');
  [5,10].forEach(v=>svg('polygon',{points:axes.map((_,i)=>pos(i,v).join(',')).join(' '),fill:'none',stroke:'#e3eaf1','stroke-width':1},chart));
  axes.forEach((_,i)=>{const [x,y]=pos(i,10);svg('line',{x1:40,y1:40,x2:x,y2:y,stroke:'#e3eaf1','stroke-width':1},chart);});
  const defs=svg('defs',{},chart);
  axes.forEach((axis,i)=>{
   const next=axes[(i+1)%6];if(axis.score===null||next.score===null)return;
   const p=pos(i,axis.score),q=pos((i+1)%6,next.score),id='home-radar-gradient-'+index+'-'+i;
   const gradient=svg('linearGradient',{id,gradientUnits:'userSpaceOnUse',x1:p[0],y1:p[1],x2:q[0],y2:q[1]},defs);
   svg('stop',{offset:'0%','stop-color':color(axis)},gradient);svg('stop',{offset:'100%','stop-color':color(next)},gradient);
   svg('polygon',{points:[[40,40],p,q].map(x=>x.join(',')).join(' '),fill:'url(#'+id+')','fill-opacity':'.14',stroke:'none'},chart);
   svg('line',{x1:p[0],y1:p[1],x2:q[0],y2:q[1],stroke:'url(#'+id+')','stroke-width':1.8},chart);
  });
  axes.forEach((axis,i)=>{if(axis.score===null)return;const p=pos(i,axis.score);
   svg('line',{x1:40,y1:40,x2:p[0],y2:p[1],stroke:color(axis),'stroke-width':.8,'stroke-opacity':'.65'},chart);
   const dot=svg('circle',{cx:p[0],cy:p[1],r:2.5,fill:color(axis),'data-sufficiency':axis.sufficiency},chart);
   svg('title',{},dot).textContent=axis.label+' · '+fa(axis.score)+' از ۱۰ · '+fa(axis.count)+' متن مرتبط';
  });
  svg('text',{x:40,y:41,'text-anchor':'middle','dominant-baseline':'middle',fill:'#07577d','font-size':16,'font-weight':800,stroke:'white','stroke-width':4,'paint-order':'stroke'},chart).textContent=card.average===null?'—':fa(card.average);
 });
}
function color(axis){return axis.sufficiency==='partial'?'#d99a37':axis.score===null?'#9aa6b5':data.mode==='interview'?'#21a6a0':'#2876b9';}
function openPreview(trigger, pin=false){
 if(pinned&&!pin&&owner!==trigger)return;
 if(owner===trigger&&!popup.hidden){pinned=pinned||pin;return;}
 pinned=pin;
 const item=data.cards.find(c=>c.id===trigger.closest('.company').dataset.companyId);if(!item)return;
 owner=trigger;const users=trigger.dataset.source==='users';
 const axes=item.ai.axes.map(a=>users?{...a,score:null,count:0,sufficiency:'insufficient'}:a);
 popup.replaceChildren();
 const heading=document.createElement('div');heading.className='radarpopup-heading';
 const title=document.createElement('strong');title.textContent=item.name+' · '+(users?'امتیاز کاربران':'تحلیل متن‌ها');
 const status=document.createElement('span');status.textContent=users?'هنوز فعال نیست':fa(item.ai.coverage_count)+' متن تحلیل‌شده';heading.append(title,status);popup.append(heading);
 const chart=svg('svg',{viewBox:'0 0 460 300',role:'img','aria-label':'شش معیار '+item.name},popup);
 const pos=(i,v)=>point(i,80*v/10,230,150);
 [5,10].forEach(v=>svg('polygon',{points:axes.map((_,i)=>pos(i,v).join(',')).join(' '),fill:'none',stroke:'#e3eaf1'},chart));
 axes.forEach((a,i)=>{const [x,y]=pos(i,10);svg('line',{x1:230,y1:150,x2:x,y2:y,stroke:'#e3eaf1'},chart);});
 axes.forEach((a,i)=>{
  const j=(i+1)%6,b=axes[j];if(a.score===null||b.score===null)return;
  const p=pos(i,a.score),q=pos(j,b.score),id='preview-gradient-'+i,defs=svg('defs',{},chart),g=svg('linearGradient',{id,gradientUnits:'userSpaceOnUse',x1:p[0],y1:p[1],x2:q[0],y2:q[1]},defs);
  svg('stop',{offset:'0%', 'stop-color':color(a)},g);svg('stop',{offset:'100%','stop-color':color(b)},g);
  svg('polygon',{points:[[230,150],p,q].map(x=>x.join(',')).join(' '),fill:'url(#'+id+')','fill-opacity':'.14'},chart);
  svg('line',{x1:p[0],y1:p[1],x2:q[0],y2:q[1],stroke:'url(#'+id+')','stroke-width':2},chart);
 });
 axes.forEach((a,i)=>{
  if(a.score!==null){const p=pos(i,a.score);svg('line',{x1:230,y1:150,x2:p[0],y2:p[1],stroke:color(a),'stroke-opacity':'.65'},chart);svg('circle',{cx:p[0],cy:p[1],r:4,fill:color(a)},chart);}
  const theta=(-90+i*60)*Math.PI/180,x=230+Math.cos(theta)*155,y=150+Math.sin(theta)*112;
  const label=svg('text',{x,y:y+4,'text-anchor':'middle',fill:'#52657c','font-size':13,'font-weight':600},chart);wrap(label,a.label,16);
  svg('tspan',{fill:color(a),'font-weight':800},label).textContent=' · '+(a.score===null?'—':fa(a.score));
  svg('tspan',{x,dy:17,'font-size':11,'font-weight':400,fill:color(a)},label).textContent=(users?'بدون داده':fa(a.count)+' متن مرتبط · '+(a.score===null?'بدون داده':a.sufficiency==='partial'?'اطلاعات محدود':'اطلاعات کافی'));
 });
 svg('text',{x:230,y:153,'text-anchor':'middle','dominant-baseline':'middle',fill:'#07577d','font-size':24,'font-weight':800,stroke:'white','stroke-width':4,'paint-order':'stroke'},chart).textContent=users||item.average===null?'—':fa(item.average);
 const legend=document.querySelector('.home-legend-v248');if(legend)popup.append(legend.cloneNode(true));
 if(axes.some(a=>a.sufficiency==='partial')){const note=document.createElement('p');note.className='preview-limit-note';note.textContent='امتیاز ابعاد کهربایی بر اساس تعداد محدودی تجربه محاسبه شده و ممکن است نمایندهٔ تجربهٔ عمومی افراد شرکت نباشد.';popup.append(note);}
 popup.hidden=false;const r=trigger.getBoundingClientRect(),w=popup.offsetWidth,h=popup.offsetHeight;
 popup.style.left=Math.max(12,Math.min(innerWidth-w-12,r.left+r.width/2-w/2))+'px';popup.style.top=Math.max(12,r.top-h-10>=12?r.top-h-10:Math.min(r.bottom+10,innerHeight-h-12))+'px';
}
function select(id,fromMap){
 selectedId=id;rows.forEach((r,key)=>r.classList.toggle('selected',key===id));markers.forEach((m,key)=>{const el=m.getElement();el.classList.toggle('jobiew-selected-marker',key===id);el.setAttribute('aria-pressed',String(key===id));if(key!==id&&m.getPopup().isOpen())m.togglePopup();});
 const row=rows.get(id),marker=markers.get(id);if(!row)return;
 if(fromMap){const list=$('list'),a=list.getBoundingClientRect(),b=row.getBoundingClientRect();if(b.top<a.top)list.scrollTop+=b.top-a.top;else if(b.bottom>a.bottom)list.scrollTop+=b.bottom-a.bottom;}
 else if(marker){map.setCenter(marker.getLngLat());if(!marker.getPopup().isOpen())marker.togglePopup();}
}
function mapStatus(title,detail){$('map-fallback-title').textContent=title;$('map-fallback-text').textContent=detail;$('map-fallback').hidden=false;$('home-map').hidden=true;$('mapcount').hidden=true;}
const load=(tag,url)=>new Promise((resolve,reject)=>{const e=document.createElement(tag);if(tag==='script'){e.src=url;e.async=true;}else{e.rel='stylesheet';e.href=url;}e.onload=resolve;e.onerror=reject;document.head.append(e);});
async function initializeMap(){
 if(map)return map;
 if(!mapLoading)mapLoading=(async()=>{if(!window.maplibregl)await Promise.all([load('link','https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.css'),load('script','https://unpkg.com/maplibre-gl@5.6.0/dist/maplibre-gl.js')]);
 if(typeof maplibregl.supported==='function'&&!maplibregl.supported())throw Error('map');
 if(typeof maplibregl.setRTLTextPlugin==='function')try{await maplibregl.setRTLTextPlugin('https://unpkg.com/@mapbox/mapbox-gl-rtl-text@0.3.0/dist/mapbox-gl-rtl-text.js',false);}catch(_){}
 $('home-map').hidden=false;
 map=new maplibregl.Map({container:'home-map',style:'https://tiles.openfreemap.org/styles/liberty',center:[51.389,35.6892],zoom:10,attributionControl:true,cooperativeGestures:true});
 map.addControl(new maplibregl.NavigationControl({showCompass:false}),'top-left');map.on('load',()=>mapLoaded=true);map.on('error',()=>{if(!mapLoaded)mapStatus('در نمایش نقشه اختلال پیش آمده است','فهرست شرکت‌ها قابل استفاده است.');});return map;})();
 try{return await mapLoading;}catch(e){mapLoading=null;throw e;}
}
async function refreshMap(){
 const payload=data;
 markers.forEach(m=>m.remove());markers.clear();
 if(!payload.cards.length){mapStatus('نتیجه‌ای پیدا نشد','شرکتی با مکان تأییدشده و این شرایط پیدا نشد.');return;}
 try{await initializeMap();if(payload!==data)return;$('home-map').hidden=false;$('map-fallback').hidden=true;if(map.resize)map.resize();
 const bounds=new maplibregl.LngLatBounds();
 for(const card of payload.cards){
  if(!rows.has(card.id)||!Array.isArray(card.coordinates)||card.coordinates.length!==2||!card.coordinates.every(Number.isFinite))continue;
  const link=document.createElement('a');link.href=rows.get(card.id).querySelector('.cname').href;link.textContent=card.name;
  const content=document.createElement('div');content.dir='rtl';content.append(link);
  const pop=new maplibregl.Popup({offset:20}).setDOMContent(content),marker=new maplibregl.Marker({color:payload.mode==='interview'?'#21A6A0':'#2876B9'}).setLngLat(card.coordinates).setPopup(pop).addTo(map);
  const el=marker.getElement();el.setAttribute('role','button');el.setAttribute('tabindex','0');el.setAttribute('aria-label',card.name);el.setAttribute('aria-pressed','false');
  el.addEventListener('click',()=>select(card.id,true));el.addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();select(card.id,true);if(!pop.isOpen())marker.togglePopup();}});
  markers.set(card.id,marker);bounds.extend(card.coordinates);
 }
 $('mapcount').textContent=fa(markers.size)+' شرکت';$('mapcount').hidden=false;
 if(markers.size>1)map.fitBounds(bounds,{padding:55,maxZoom:13});else if(markers.size===1)map.setCenter(markers.values().next().value.getLngLat());
 if(selectedId&&rows.has(selectedId))select(selectedId,false);else selectedId=null;
 }catch(_){if(payload===data)mapStatus('نقشه در این مرورگر در دسترس نیست','فهرست شرکت‌ها قابل استفاده است.');}
}
function saveMode(){const url=new URL(appliedUrl);modeStates.set(data.mode,[...url.searchParams].filter(([k])=>k==='coverage'||k==='family'||k.startsWith('min_')));}
function formUrl(form){const url=new URL(form.action,location.href);url.search=new URLSearchParams(new FormData(form)).toString();return url;}
let drawerBaseline=null;
function closeDrawer(){const drawer=$('drawer');if(drawer.inert)return;stopDemo();drag=-1;drawer.inert=true;drawer.classList.remove('show');$('scrim').hidden=true;$('scrim').classList.remove('show');$('open').setAttribute('aria-expanded','false');body.style.overflow='';(drawerState||[]).forEach(e=>e.inert=false);drawerState=null;if(drawerBaseline){for(const [name,value] of drawerBaseline){const el=$('filter-form').elements.namedItem(name);if(el)el.value=value;}drawerBaseline=null;drawFilter();}$('open').focus();}
function openDrawer(){closePreview();const drawer=$('drawer');if(!drawer.inert)return;drawerBaseline=[...new FormData($('filter-form'))];drawerState=[...body.children].filter(e=>e!==drawer&&e!==$('scrim')&&!e.inert);drawerState.forEach(e=>e.inert=true);drawer.inert=false;drawer.classList.add('show');$('scrim').hidden=false;$('scrim').classList.add('show');$('open').setAttribute('aria-expanded','true');body.style.overflow='hidden';$('close').focus();drawFilter();stopDemo();demoTimer=setTimeout(demo,400);}
const selectors=()=>[...document.querySelectorAll('#filter-form select[data-axis-index]')];
function stopDemo(){clearTimeout(demoTimer);$('drag-hint')?.remove();}
function demo(){
 if($('drawer').inert)return;
 const guide=svg('g',{id:'drag-hint','pointer-events':'none','aria-hidden':'true'},$('handles'));
 svg('line',{x1:180,y1:150,x2:180,y2:70,stroke:'var(--filter-accent)','stroke-width':2,'stroke-dasharray':'4 5'},guide);
 svg('circle',{cx:180,cy:150,r:18,fill:'none',stroke:'var(--filter-accent)','stroke-width':2,class:'demo-ring-v252'},guide);
 svg('text',{x:205,y:115,fill:'var(--filter-accent)','font-size':12},guide).textContent=compact.matches?'بکش':'برای تعیین امتیاز، بکش';
 demoTimer=setTimeout(stopDemo,4800);
}
function setAxis(i,value){stopDemo();const s=selectors()[i];s.value=value?String(value):'';drawFilter();}
function drawFilter(){
 const hex=$('hex'),active=$('active'),handles=$('handles'),labels=$('labels');if(!hex)return;
 $('drawer').dataset.enhanced='1';hex.setAttribute('viewBox',compact.matches?'10 15 340 330':'-110 -28 600 440');active.replaceChildren();handles.replaceChildren();labels.replaceChildren();
 const inputs=selectors(),values=inputs.map(s=>s.value?Number(s.value):null),radius=v=>30+100*(v-1)/9,pts=values.map((v,i)=>v===null?null:point(i,radius(v),180,180));
 if(pts.every(Boolean))svg('polygon',{points:pts.map(p=>p.join(',')).join(' '),fill:'var(--filter-accent)','fill-opacity':'.12',stroke:'var(--filter-accent)','stroke-width':3},active);
 else pts.forEach((p,i)=>{const q=pts[(i+1)%6];if(p&&q){svg('polygon',{points:[[180,180],p,q].map(x=>x.join(',')).join(' '),fill:'var(--filter-accent)','fill-opacity':'.12'},active);svg('line',{x1:p[0],y1:p[1],x2:q[0],y2:q[1],stroke:'var(--filter-accent)','stroke-width':3},active);}});
 inputs.forEach((s,i)=>{
  const v=values[i],p=pts[i]||point(i,30,180,180),label=s.dataset.axisLabel;
  if(v!==null)svg('line',{x1:180,y1:180,x2:p[0],y2:p[1],stroke:'var(--filter-accent)'},active);
  const knob=svg('circle',{cx:p[0],cy:p[1],r:12,class:'knob',opacity:v===null?.45:1,tabindex:compact.matches?-1:0,role:'slider','data-knob':i,'aria-label':'حداقل امتیاز '+label,'aria-valuemin':1,'aria-valuemax':10,'aria-valuenow':v??1,'aria-valuetext':v===null?'بدون شرط':fa(v)},handles);
  svg('text',{x:p[0],y:p[1],class:'knobnumber'},handles).textContent=v===null?'—':fa(v);
  if(!compact.matches){const [x,y]=point(i,180,180,180),t=svg('text',{x,y:y+4,'text-anchor':'middle',class:'axislabel'},labels);wrap(t,label,17);
   const bounds=t.getBBox(),left=x<130,fo=svg('foreignObject',{x:left?bounds.x-39:bounds.x+bounds.width+5,y:bounds.y-4,width:34,height:36},labels);
   const check=document.createElement('input');check.type='checkbox';check.className='axis-enabled';check.id='axis-enabled-'+i;check.dataset.enable=i;check.checked=v!==null;check.setAttribute('aria-label','فعال کردن شرط '+label);fo.append(check);
  }
  const check=document.querySelector('#mobile-axis-controls [data-enable="'+i+'"]');if(check)check.checked=v!==null;
  const control=s.closest('.mobile-axis-control'),range=control.querySelector('.mobile-axis-range');range.hidden=false;range.value=v??1;range.disabled=v===null;range.setAttribute('aria-valuetext',v===null?'بدون شرط':fa(v));
  control.querySelector('.mobile-axis-label').textContent=label+' · '+(v===null?'بدون شرط':fa(v));
 });
}
function bindDrawer(){
 const hex=$('hex');if(!hex)return;drawFilter();
 hex.addEventListener('pointerdown',e=>{const knob=e.target.closest('[data-knob]');if(!knob)return;drag=+knob.dataset.knob;if(!selectors()[drag].value)setAxis(drag,5);hex.setPointerCapture(e.pointerId);e.preventDefault();});
 hex.addEventListener('pointermove',e=>{if(drag<0)return;const m=hex.getScreenCTM();if(!m)return;const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(m.inverse()),a=(-90+drag*60)*Math.PI/180;const value=Math.max(1,Math.min(10,Math.round(1+((p.x-180)*Math.cos(a)+(p.y-180)*Math.sin(a)-30)*9/100)));if(selectors()[drag].value!==String(value))setAxis(drag,value);});
 for(const type of ['pointerup','pointercancel','lostpointercapture'])hex.addEventListener(type,()=>drag=-1);
}
async function update(url,{push=true,replace=false,keepDrawer=false}={}){
 url=new URL(url,location.href);if(url.origin!==location.origin||url.pathname!==location.pathname)return;
 clearTimeout(searchTimer);closePreview();if(!$('drawer').inert)closeDrawer();if(requestController)requestController.abort();const controller=new AbortController();requestController=controller;const id=++sequence;
 announce('در حال به‌روزرسانی شرکت‌ها…');document.querySelector('.workspace').setAttribute('aria-busy','true');
 try{
  const response=await fetch(url,{credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{'X-Requested-With':'XMLHttpRequest'}});
  if(!response.ok||new URL(response.url).origin!==location.origin)throw Error('result');
  const doc=new DOMParser().parseFromString(await response.text(),'text/html');if(doc.body.dataset.referenceInteractions!=='252')throw Error('version');
  const nodes=['.intro form','.workspace-title','.discovery-results-bar','.companies-panel','#drawer','#home-discovery-v252','#compare-nav','.mobile-compare-v251'];
  if(!nodes.every(s=>doc.querySelector(s)&&document.querySelector(s)))throw Error('fragment');
  if(id!==sequence)return;
  const focused=document.activeElement?.id,search=$('search'),caret=search.selectionStart;
  saveMode();nodes.forEach(s=>document.querySelector(s).replaceWith(document.importNode(doc.querySelector(s),true)));
  body.dataset.evaluation=doc.body.dataset.evaluation;appliedUrl=url.href;
  if(push)history.pushState(null,'',url);else if(replace)history.replaceState(null,'',url);
  readPayload();bindDrawer();document.querySelector('.sort-control').closest('form').classList.add('sort-live-v251');
  if(focused&&$(focused)){ $(focused).focus({preventScroll:true});if(focused==='search'&&caret!==null)try{$('search').setSelectionRange(caret,caret);}catch(_){} }
  announce('');refreshMap();if(keepDrawer)openDrawer();
 }catch(e){if(id===sequence&&e.name!=='AbortError'){announce('به‌روزرسانی انجام نشد. نتایج قبلی حفظ شده‌اند؛ دوباره تلاش کن.');if(!push&&!replace)history.replaceState(null,'',appliedUrl);}}
 finally{if(id===sequence)document.querySelector('.workspace').removeAttribute('aria-busy');}
}
document.addEventListener('submit',e=>{const form=e.target;if(!form.matches('.intro form,.discovery-tools,#filter-form'))return;e.preventDefault();update(formUrl(form));});
document.addEventListener('input',e=>{if(e.target.matches('#drawer [data-range]')){setAxis(+e.target.dataset.range,Number(e.target.value));return;}if(e.target.id!=='search')return;clearTimeout(searchTimer);if(requestController){++sequence;requestController.abort();}const url=formUrl(e.target.form);searchTimer=setTimeout(()=>update(url,{push:false,replace:true}),280);});
document.addEventListener('change',e=>{const t=e.target;if(t.id==='sort'){update(formUrl(t.form));return;}if(t.id==='family-filter'){const url=new URL(appliedUrl);if(t.value)url.searchParams.set('family',t.value);else url.searchParams.delete('family');url.searchParams.delete('page');update(url,{keepDrawer:true});return;}if(t.matches('#drawer [data-enable]')){const i=+t.dataset.enable;setAxis(i,t.checked?5:null);if(t.id)$(t.id)?.focus();return;}if(t.matches('#drawer select[data-axis-index]'))drawFilter();});
document.addEventListener('click',e=>{
 const trigger=e.target.closest('.radartrigger');if(trigger){e.preventDefault();openPreview(trigger,true);return;}
 closePreview();
 if(e.target.closest('#open')){openDrawer();return;}
 if(e.target.closest('#close,#scrim')){closeDrawer();return;}
 if(e.target.closest('#reset')){selectors().forEach(s=>s.value='');$('coverage-filter').value='all';if($('family-filter'))$('family-filter').value='';drawFilter();update(formUrl($('filter-form')),{keepDrawer:true});return;}
 const link=e.target.closest('.pagination a,.active-filter-chip,.clear-filter-link,.no-results a,.mode-button');
 if(link&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey&&e.button===0){e.preventDefault();const url=new URL(link.href);if(link.dataset.mode){const current=new URL(appliedUrl);if(link.dataset.mode===data.mode)return;for(const [k,v] of modeStates.get(link.dataset.mode)||[])url.searchParams.set(k,v);url.searchParams.set('q',$('search').value);url.searchParams.set('sort',$('sort').value);}update(url);return;}
 const row=e.target.closest('#list article.company');if(row&&!e.target.closest('a,button'))select(row.dataset.companyId,false);
});
document.addEventListener('pointerover',e=>{const t=e.target.closest('.radartrigger');if(t&&!t.contains(e.relatedTarget)&&e.pointerType!=='touch')openPreview(t);});
document.addEventListener('pointerout',e=>{const t=e.target.closest('.radartrigger');if(t&&!t.contains(e.relatedTarget))closeTransientPreview();});
document.addEventListener('focusin',e=>{const t=e.target.closest('.radartrigger');if(t)openPreview(t);if(!$('drawer').inert&&!$('drawer').contains(e.target))$('close').focus();});
document.addEventListener('focusout',e=>{if(e.target.closest('.radartrigger'))closeTransientPreview();});
document.addEventListener('scroll',closeTransientPreview,{capture:true,passive:true});window.addEventListener('resize',closeTransientPreview);
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){closePreview();if(!$('drawer').inert){e.preventDefault();closeDrawer();}return;}
 const knob=e.target.closest('[data-knob]');if(knob&&['ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const i=+knob.dataset.knob,v=Number(selectors()[i].value||5);setAxis(i,e.key==='Home'?1:e.key==='End'?10:Math.max(1,Math.min(10,v+(['ArrowUp','ArrowRight'].includes(e.key)?1:-1))));document.querySelector('[data-knob="'+i+'"]').focus();return;}
 if(!$('drawer').inert&&e.key==='Tab'){const items=[...$('drawer').querySelectorAll('button,select,input,[tabindex="0"]')].filter(el=>el.getClientRects().length&&!el.disabled&&getComputedStyle(el).visibility!=='hidden');const first=items[0],last=items.at(-1);if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}return;}
 if(e.target.matches('#list article.company')&&['Enter',' '].includes(e.key)){e.preventDefault();select(e.target.dataset.companyId,false);}
});
window.addEventListener('popstate',()=>update(location.href,{push:false}));compact.addEventListener('change',drawFilter);
readPayload();bindDrawer();document.querySelector('.discovery-tools').classList.add('sort-live-v251');refreshMap();
})();
