(() => {
  'use strict';
  const form=document.querySelector('[data-assessment-policy]');
  if (!form) return;
  const boxes=Array.from(form.querySelectorAll('input[name="enabled_ids"]'));
  const counter=form.querySelector('[data-policy-selected]');
  function refresh(){if(counter)counter.textContent=String(boxes.filter(b=>b.checked).length);}
  form.querySelectorAll('[data-policy-check]').forEach(button=>button.addEventListener('click',()=>{
    boxes.forEach(box=>{box.checked=button.dataset.policyCheck==='1';});refresh();
  }));
  form.addEventListener('change',refresh);refresh();
})();
