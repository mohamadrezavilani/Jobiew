/* Jobiew v2.1: visual SVG controls are a mirror of ordinary HTML selects.
 * Server-side filtering is authoritative; no unapproved scores on client.
 */
(() => {
  'use strict';
  const svg = document.getElementById('filter-six-preview');
  const shapes = document.getElementById('filter-six-shapes');
  const selectors = [...document.querySelectorAll('#filter-form select[data-axis-index]')];
  if (!svg || !shapes || selectors.length !== 6) return;
  const NS = 'http://www.w3.org/2000/svg';
  const CENTER = 160, RADIUS = 112;
  let activeDrag = -1;
  const create = (tag, attrs) => {
    const node = document.createElementNS(NS, tag);
    Object.entries(attrs || {}).forEach(([key, val]) => node.setAttribute(key, String(val)));
    shapes.appendChild(node);
    return node;
  };
  const ray = i => {
    const theta = (-90 + 60 * i) * Math.PI / 180;
    return {dx:Math.cos(theta), dy:Math.sin(theta)};
  };
  function draw() {
    shapes.replaceChildren();
    for (const [i, select] of selectors.entries()) {
      const {dx, dy} = ray(i);
      create('line', {
        x1:CENTER, y1:CENTER,
        x2:(CENTER + dx * RADIUS).toFixed(2),
        y2:(CENTER + dy * RADIUS).toFixed(2),
        stroke:'#c6d6de', 'stroke-width':2,
      });
      if (!select.value) continue;
      const value = Number(select.value);
      const x = CENTER + dx * RADIUS * value / 10;
      const y = CENTER + dy * RADIUS * value / 10;
      const circle = create('circle', {
        cx:x.toFixed(2), cy:y.toFixed(2), r:9, fill:'#118e93',
        'data-handle-index':i, tabindex:-1, 'aria-hidden':'true',
        style:'cursor:grab',
      });
      const title = document.createElementNS(NS, 'title');
      title.textContent = select.dataset.axisLabel + ': حداقل ' + value;
      circle.appendChild(title);
    }
  }
  selectors.forEach(input => input.addEventListener('change', draw));
  svg.addEventListener('pointerdown', event => {
    const node = event.target.closest('[data-handle-index]');
    if (!node) return;
    activeDrag = Number(node.getAttribute('data-handle-index'));
    svg.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  svg.addEventListener('pointermove', event => {
    if (activeDrag < 0) return;
    const m = svg.getScreenCTM();
    if (!m) return;
    const point = svg.createSVGPoint();
    point.x = event.clientX; point.y = event.clientY;
    const local = point.matrixTransform(m.inverse());
    const {dx, dy} = ray(activeDrag);
    const projection = (local.x - CENTER) * dx + (local.y - CENTER) * dy;
    const value = Math.min(10, Math.max(1, Math.round(projection / RADIUS * 10)));
    const select = selectors[activeDrag];
    if (select.value !== String(value)) {
      select.value = String(value);
      draw();
    }
  });
  const stop = () => { activeDrag = -1; };
  svg.addEventListener('pointerup', stop);
  svg.addEventListener('pointercancel', stop);
  svg.addEventListener('lostpointercapture', stop);
  draw();
})();
