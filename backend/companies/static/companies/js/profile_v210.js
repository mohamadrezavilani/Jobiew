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
