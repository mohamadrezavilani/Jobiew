"use strict";
document.addEventListener("DOMContentLoaded",()=>{document.querySelectorAll("form[data-jw-select]").forEach(form=>{
  const inputs=[...form.querySelectorAll('input[name="selected"]:not(:disabled)')];
  const counter=form.querySelector("[data-selected-count]");
  const update=()=>{if(counter)counter.textContent=inputs.filter(i=>i.checked).length+" از "+inputs.length+" انتخاب شده";};
  form.querySelectorAll("button[data-select]").forEach(button=>button.addEventListener("click",()=>{inputs.forEach(input=>{input.checked=button.dataset.select==="all";});update();}));
  inputs.forEach(input=>input.addEventListener("change",update));update();
});});
