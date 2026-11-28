/* Jobiew v2.1: behavior preserved from user-supplied how design. */
"use strict";
function updateAnchorOffset(){const header=document.querySelector('.top');const sticky=getComputedStyle(header).position==='sticky';document.documentElement.style.setProperty('--anchor-offset',(sticky?Math.ceil(header.getBoundingClientRect().height)+24:24)+'px');}
updateAnchorOffset();
window.addEventListener('resize',updateAnchorOffset);
if('ResizeObserver' in window)new ResizeObserver(updateAnchorOffset).observe(document.querySelector('.top'));
if(document.fonts)document.fonts.ready.then(updateAnchorOffset);

