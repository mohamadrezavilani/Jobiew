/* Purely local preview: never writes, requests, stores or submits a vote. */
(() => {
  'use strict';
  const svg = document.getElementById('vote-preview-chart');
  const container = document.getElementById('vote-chart-values');
  const count = document.getElementById('preview-count');
  const selectors = [...document.querySelectorAll('[data-preview-index]')];
  if (!svg || !container || !count || selectors.length !== 6) return;
  const NS = 'http://www.w3.org/2000/svg';
  const point = (index, score) => {
    const angle = Math.PI * (-90 + index * 60) / 180;
    return [120 + Math.cos(angle) * 102 * score / 10,
            120 + Math.sin(angle) * 102 * score / 10];
  };
  function render() {
    const values = selectors.map(input => input.value === '' ? null : Number(input.value));
    container.replaceChildren();
    const valid = values.filter(value => value !== null).length;
    if (valid === 6) {
      const polygon = document.createElementNS(NS, 'polygon');
      polygon.setAttribute('points', values.map((score, index) =>
        point(index, score).map(v => v.toFixed(1)).join(',')).join(' '));
      polygon.setAttribute('fill', '#21a6a03b');
      polygon.setAttribute('stroke', '#087a88');
      polygon.setAttribute('stroke-width', '2.5');
      container.appendChild(polygon);
    }
    values.forEach((value, index) => {
      if (value === null) return; // Unknown has no vertex: never fake zero.
      const circle = document.createElementNS(NS, 'circle');
      const [x, y] = point(index, value);
      circle.setAttribute('cx', x.toFixed(1));
      circle.setAttribute('cy', y.toFixed(1));
      circle.setAttribute('r', '4.5');
      circle.setAttribute('fill', '#087a88');
      const title = document.createElementNS(NS, 'title');
      title.textContent = selectors[index].closest('.rating-row').querySelector('strong').textContent
        + ': ' + value + ' از ۱۰';
      circle.appendChild(title);
      container.appendChild(circle);
    });
    count.textContent = valid
      ? valid + ' معیار از ۶ معیار به‌صورت محلی امتیازدهی شده‌اند.'
      : 'هنوز معیاری امتیازدهی نشده است.';
  }
  selectors.forEach(input => input.addEventListener('change', render));
  render();
})();