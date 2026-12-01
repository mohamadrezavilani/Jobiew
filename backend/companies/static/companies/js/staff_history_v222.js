/* Numeric history: independently plotted, release-gated snapshot axes.
 * No fetch, persistence, synthetic points or interpolation across missing scores.
 */
(() => {
  'use strict';
  function initialize(interviewChecks=[]) {
  const source = document.getElementById('proof-history-json-v241') || document.getElementById('staff-history-json-v222');
  if (!source) return;
  let history;
  try { history = JSON.parse(source.textContent); } catch (_) { return; }
  const ns = 'http://www.w3.org/2000/svg';
  const colors = ['#07577d','#e49a32','#8092ad','#3c88cf','#21a6a0','#a76e48'];
  const number = n => n.toLocaleString('fa-IR', {maximumFractionDigits: 2});
  const date = t => new Date(t).toLocaleString('fa-IR');
  function el(parent, tag, attrs, content) {
    const node = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
    if (content !== undefined) node.textContent = content;
    parent.appendChild(node);
    return node;
  }
  function valid(a) {
    return a && typeof a.score === 'number' && Number.isFinite(a.score)
      && a.score >= 1 && a.score <= 10 && Number.isInteger(a.count) && a.count > 0
      && ['partial', 'sufficient'].includes(a.sufficiency);
  }
  for (const kind of ['work', 'interview']) {
    const svg = document.getElementById('observed-history-' + kind);
    const controls = document.getElementById('history-controls-' + kind);
    const detail = document.getElementById('history-detail-' + kind);
    const scope = history[kind];
    if (!svg || !controls || !detail || !Array.isArray(scope?.points)
        || !Array.isArray(scope.axis_labels) || scope.axis_labels.length !== 6) continue;
    const rows = scope.points.map(row => ({time: Date.parse(row.captured_at), axes: row.axes, breakBefore: row.break_before === true}))
      .filter(row => Number.isFinite(row.time) && Array.isArray(row.axes) && row.axes.length === 6)
      .sort((a,b) => a.time-b.time);
    if (!rows.length) continue;
    const first = rows[0].time, last = rows[rows.length-1].time;
    const x = t => first === last ? 330 : 46 + 568 * (t-first)/(last-first);
    const y = s => 310 - 280*(s-1)/9;
    const checked = [];
    for (let i=0; i<6; i++) {
      const label = document.createElement('label');
      const box = document.createElement('input');
      box.type = 'checkbox'; box.checked = kind==='interview'&&typeof interviewChecks[i]==='boolean'?interviewChecks[i]:true;
      box.dataset.historyAxis = String(i);
      const swatch = document.createElement('span');
      swatch.className = 'history-axis-swatch';
      swatch.style.backgroundColor = colors[i]; swatch.setAttribute('aria-hidden','true');
      label.append(box, swatch, document.createTextNode(scope.axis_labels[i]));
      controls.appendChild(label); checked.push(box);
      box.addEventListener('change', render);
      const highlight=()=>{svg.querySelectorAll('[data-history-axis]').forEach(node=>node.style.opacity=node.getAttribute('data-history-axis')===String(i)?'1':'.22');};
      const restore=()=>svg.querySelectorAll('[data-history-axis]').forEach(node=>node.style.opacity='');
      label.addEventListener('mouseenter',highlight);label.addEventListener('mouseleave',restore);
      label.addEventListener('focusin',highlight);label.addEventListener('focusout',restore);
    }
    function render() {
      svg.replaceChildren();
      detail.textContent = 'برای دیدن جزئیات، نقطه‌ای را انتخاب کنید.';
      for (const value of [1,2,4,6,8,10]) {
        el(svg,'line',{x1:46,y1:y(value),x2:614,y2:y(value),stroke:'#dae5eb','stroke-width':1});
        el(svg,'text',{x:28,y:y(value)+4,'text-anchor':'middle',fill:'#586d82','font-size':12},number(value));
      }
      for(let j=0;j<=20;j++){const pos=46+j*568/20;el(svg,'line',{x1:pos,x2:pos,y1:30,y2:310,stroke:'#edf2f5','stroke-width':.8});}
      let count = 0;
      for (let i=0; i<6; i++) {
        if (!checked[i].checked) continue;
        let segment = [];
        function flush() {
          if (segment.length > 1) el(svg,'polyline',{points:segment.join(' '),fill:'none',
            stroke:colors[i],'stroke-width':2.5,'stroke-linejoin':'round','data-history-axis':i});
          segment = [];
        }
        for (const row of rows) {
          if (row.breakBefore) flush();
          const a = row.axes[i];
          if (!valid(a)) { flush(); continue; }
          segment.push(x(row.time)+','+y(a.score));
        }
        flush();
        for (const row of rows) {
          const a = row.axes[i];
          if (!valid(a)) continue;
          count++;
          const message = scope.axis_labels[i]+' · '+date(row.time)+' · '+number(a.score)
            +' از ۱۰ · '+number(a.count)+' متن · '+(a.sufficiency==='partial'?'اطلاعات ناقص':'اطلاعات کافی');
          const p = el(svg,'circle',{cx:x(row.time),cy:y(a.score),r:4.8,fill:colors[i],
            stroke:a.sufficiency==='partial'?'#d99a37':'#fff','stroke-width':2,
            tabindex:0,role:'button','aria-label':message,'data-history-axis':i});
          el(p,'title',{},message);
          const show = () => {detail.textContent=message;};
          p.addEventListener('click',show);
          p.addEventListener('mouseenter',show);
          p.addEventListener('focus',show);
          p.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show();}});
        }
      }
      if (first===last) el(svg,'text',{x:330,y:337,'text-anchor':'middle',fill:'#586d82','font-size':11},new Date(first).toLocaleDateString('fa-IR'));
      else for (const [t,pos,anchor] of [[first,46,'start'],[last,614,'end']]) el(svg,'text',{x:pos,y:337,'text-anchor':anchor,fill:'#586d82','font-size':11},new Date(t).toLocaleDateString('fa-IR'));
      if (!count) detail.textContent='برای معیارهای انتخاب‌شده نقطهٔ دارای داده وجود ندارد.';
    }
    render();
  }
  }
  initialize();
  document.addEventListener('jobiew:profile-scope-changed',event=>initialize(event.detail?.interviewChecks||[]));
})();
