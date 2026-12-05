/* Bounded, server-produced class -> subject IDs. POST validates the same scope. */
(() => {
  'use strict';
  const data = document.getElementById('school-subject-choices');
  const subject = document.querySelector('select[name="subject_id"]');
  if (!data || !subject) return;
  let byClass;
  try { byClass = JSON.parse(data.textContent); } catch (_) { return; }
  if (!byClass || !Object.keys(byClass).length) return;
  const form = subject.closest('form');
  if (!form) return;
  const choices = Array.from(subject.options).map(o => ({value:o.value, text:o.textContent}));
  function update() {
    const single = form.querySelector('select[name="school_class_id"]');
    const selected = single ? (single.value ? [single.value] : []) :
      Array.from(form.querySelectorAll('input[name="school_class_ids"]:checked')).map(i=>i.value);
    const allowed = selected.length ? new Set((byClass[selected[0]] || []).map(String)) : null;
    for (const cid of selected.slice(1)) {
      const ids = new Set((byClass[cid] || []).map(String));
      for (const sid of allowed) if (!ids.has(sid)) allowed.delete(sid);
    }
    const previous = subject.value;
    subject.replaceChildren(...choices.filter(o=>!o.value || !allowed || allowed.has(o.value))
      .map(o=>new Option(o.text,o.value)));
    subject.value = choices.some(o=>o.value===previous && (!allowed || allowed.has(o.value))) ? previous : '';
    if (subject.value !== previous) subject.dispatchEvent(new Event('change',{bubbles:true}));
  }
  form.addEventListener('change',event=>{
    if (event.target.matches('[name="school_class_id"], [name="school_class_ids"]')) update();
  });
  update();
})();
