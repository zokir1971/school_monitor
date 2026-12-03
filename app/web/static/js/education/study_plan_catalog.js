/* Local filtering of the already-loaded catalog: no additional database requests. */
(() => {
  'use strict';
  function matches(row, filters) {
    const search=(filters.search || '').trim().toLocaleLowerCase();
    if (search && !String(row.search || '').toLocaleLowerCase().includes(search)) return false;
    for (const key of ['delivery','grade','language','track','status']) {
      if (filters[key] && String(row[key]) !== filters[key]) return false;
    }
    if (filters.year && (!/^\d{4}$/.test(filters.year) || Number(filters.year)<Number(row.yearFrom) || Number(filters.year)>Number(row.yearTo))) return false;
    return true;
  }
  if (typeof module !== 'undefined') module.exports={matches};
  if (typeof document === 'undefined') return;
  const page=document.querySelector('[data-study-catalog]');
  if (!page) return;
  const controls=Array.from(page.querySelectorAll('[data-filter]'));
  const groups=Array.from(page.querySelectorAll('[data-catalog-group]'));
  const documents=Array.from(page.querySelectorAll('[data-catalog-document]'));
  const rows=Array.from(page.querySelectorAll('[data-catalog-row]'));
  [...groups,...documents].forEach(item => { item.dataset.initialOpen=item.open?'1':'0'; });
  function selected() {
    page.querySelector('[data-catalog-selected]').textContent=String(rows.filter(row=>!row.hidden && row.querySelector('input[name^="publish_version_"]')?.checked).length);
  }
  function apply() {
    const filters=Object.fromEntries(controls.map(input=>[input.dataset.filter,input.value]));
    const active=Object.values(filters).some(value=>value.trim());
    let found=0;
    rows.forEach(row=>{
      row.hidden=!matches(row.dataset,filters);
      const input=row.querySelector('input[name^="publish_version_"]');
      if (input) input.disabled=row.hidden;
      if (!row.hidden) found++;
    });
    groups.forEach(group=>{
      const visible=Array.from(group.querySelectorAll('[data-catalog-row]')).filter(row=>!row.hidden);
      group.hidden=!visible.length;
      group.querySelector('[data-group-count]').textContent=String(visible.length);
      for (const status of ['draft','published']) group.querySelector(`[data-group-${status}]`).textContent=String(visible.filter(row=>row.dataset.status===status).length);
      group.open=active?Boolean(visible.length):group.dataset.initialOpen==='1';
    });
    documents.forEach(item=>{
      const count=Array.from(item.querySelectorAll('[data-catalog-row]')).filter(row=>!row.hidden).length;
      item.hidden=!count;item.querySelector('[data-document-count]').textContent=String(count);
      item.open=active?Boolean(count):item.dataset.initialOpen==='1';
    });
    page.querySelector('[data-catalog-found]').textContent=String(found);
    page.querySelector('[data-catalog-empty]').hidden=found>0;
    selected();
  }
  controls.forEach(input=>{ input.addEventListener('input',apply);input.addEventListener('change',apply); });
  rows.forEach(row=>row.querySelector('input[name^="publish_version_"]')?.addEventListener('change',selected));
  page.querySelector('[data-catalog-reset]').addEventListener('click',()=>{controls.forEach(input=>{input.value='';});apply();});
  apply();
})();
