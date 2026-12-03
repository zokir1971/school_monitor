(() => {
 'use strict';
 const form=document.getElementById('school-profile-form');if(!form)return;
 const boxes=()=>Array.from(document.querySelectorAll('[data-school-profile]'));
 const selected=()=>{form.querySelector('[name=scope][value=selected]').checked=true;};
 document.querySelectorAll('[data-profile-select]').forEach(button=>button.addEventListener('click',()=>{boxes().forEach(box=>{box.checked=button.dataset.profileSelect==='all';});selected();}));
 boxes().forEach(box=>box.addEventListener('change',selected));
})();
