"use strict";
document.addEventListener("DOMContentLoaded",()=>{document.querySelectorAll("form[data-jw-select]").forEach(form=>{form.querySelectorAll("button[data-select]").forEach(button=>button.addEventListener("click",()=>{form.querySelectorAll('input[name="selected"]:not(:disabled)').forEach(input=>{input.checked=button.dataset.select==="all";});}));});});
