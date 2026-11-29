/* Private staff-only history visualization. Data comes from Django's safe JSON script.
 * Never fetch a public endpoint, synthesize older points or persist client data.
 */
(() => {
  'use strict';
  const source = document.getElementById('staff-history-json-v222');
  if (!source) return;
  let history;
  try { history = JSON.parse(source.textContent); }
  catch (_) { return; }
  const ns = 'http://www.w3.org/2000/svg';
  function element(parent, tag, attrs, content) {
    const node = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      node.setAttribute(key, String(value));
    }
    if (content !== undefined) node.textContent = content;
    parent.appendChild(node);
    return node;
  }
  for (const kind of ['work', 'interview']) {
    const svg = document.getElementById('observed-history-' + kind);
    const rows = history[kind]?.points;
    if (!svg || !Array.isArray(rows) || rows.length === 0) continue;
    const observed = rows.map(row => ({
      instant: Date.parse(row.captured_at),
      score: Number(row.average),
      count: Number(row.coverage_count),
      date: row.captured_at,
    })).filter(row => Number.isFinite(row.instant)
      && Number.isFinite(row.score) && row.score >= 1 && row.score <= 10
      && Number.isInteger(row.count) && row.count > 0);
    if (!observed.length) continue;
    const times = observed.map(row => row.instant);
    const first = Math.min(...times);
    const last = Math.max(...times);
    const x = t => first === last ? 325 : 46 + 568 * (t - first) / (last - first);
    const y = score => 151 - 122 * (score - 1) / 9;
    for (const value of [1, 5, 10]) {
      element(svg, 'line', {
        x1:46, y1:y(value), x2:614, y2:y(value), stroke:'#dae5eb',
        'stroke-width':'1',
      });
      element(svg, 'text', {x:28,y:y(value)+4,'text-anchor':'middle',
        fill:'#586d82','font-size':12},String(value));
    }
    if (observed.length > 1) {
      element(svg, 'polyline', {
        points: observed.map(row => x(row.instant).toFixed(2) + ',' +
          y(row.score).toFixed(2)).join(' '),
        fill:'none',stroke:'#168a91','stroke-width':2.8,
        'stroke-linecap':'round','stroke-linejoin':'round',
      });
    }
    for (const row of observed) {
      const point = element(svg,'circle',{
        cx:x(row.instant).toFixed(2),cy:y(row.score).toFixed(2),r:4.7,
        fill:'#07577d',stroke:'#fff','stroke-width':1.2,
      });
      element(point,'title',{},'زمان ثبت: '+row.date+
        ' · میانگین محورهای دارای امتیاز: '+row.score+
        ' از ۱۰ · تعداد متن دارای امتیاز: '+row.count);
    }
    if (last !== first) {
      element(svg,'text',{x:46,y:178,'text-anchor':'start',fill:'#5b7084',
        'font-size':11},new Date(first).toLocaleDateString('fa-IR'));
      element(svg,'text',{x:614,y:178,'text-anchor':'end',fill:'#5b7084',
        'font-size':11},new Date(last).toLocaleDateString('fa-IR'));
    } else {
      element(svg,'text',{x:325,y:178,'text-anchor':'middle',fill:'#5b7084',
        'font-size':11},new Date(first).toLocaleDateString('fa-IR'));
    }
  }
})();