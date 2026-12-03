/* Use the normative row ratio, including short school years. Never assume 34 weeks. */
(() => {
  'use strict';
  function cents(value) {
    const match = String(value).trim().replace(',', '.').match(/^(\d+)(?:\.(\d{1,2}))?$/);
    return match ? BigInt(match[1]) * 100n + BigInt((match[2] || '').padEnd(2, '0')) : null;
  }
  function format(value) {
    return `${value / 100n}.${String(value % 100n).padStart(2, '0')}`;
  }
  function annualHours(value, weeklyNorm, annualNorm) {
    const w = cents(value), nw = cents(weeklyNorm), na = cents(annualNorm);
    if (w === null || nw === null || na === null || nw === 0n) return null;
    return w * na % nw === 0n ? format(w * na / nw) : null;
  }
  // CommonJS export allows the same arithmetic to be tested outside the browser.
  if (typeof module !== 'undefined') module.exports = {cents, format, annualHours};
  if (typeof document === 'undefined') return;
  document.querySelectorAll('[data-study-hours]').forEach(form => {
    const rows = Array.from(form.querySelectorAll('[data-study-row]'));
    const value = el => 'value' in el ? el.value : el.textContent;
    function totals() {
      ['weekly', 'annual'].forEach(key => {
        let total = 0n, valid = true;
        rows.forEach(row => {
          const n = cents(value(row.querySelector(`[data-study-${key}]`)));
          if (n === null) valid = false;
          else total += n;
        });
        form.querySelectorAll(`[data-study-total-${key}]`).forEach(output => { output.textContent = valid ? format(total) : '—'; });
      });
    }
    rows.forEach(row => {
      const weekly = row.querySelector('input[data-study-weekly]');
      const annual = row.querySelector('input[data-study-annual]');
      if (!weekly || !annual || row.dataset.component !== 'variable') return;
      annual.readOnly = true;
      const update = () => {
        const result = annualHours(weekly.value, row.dataset.normWeekly, row.dataset.normAnnual);
        annual.value = result === null ? '' : result;
        const n = cents(weekly.value), limit = cents(weekly.dataset?.studyMax || row.dataset.normWeekly);
        weekly.setCustomValidity(result === null || n > limit ? form.dataset.ratioError : '');
        const unsaved = form.querySelector('[data-study-unsaved]');
        if (unsaved) unsaved.hidden = false;
        totals();
      };
      const editor = row.querySelector('[data-course-editor]');
      if (editor) {
        const list = editor.querySelector('[data-course-list]');
        const marker = editor.querySelector('[data-course-marker]');
        const add = editor.querySelector('[data-course-add]');
        let next = Math.max(0, ...Array.from(list.querySelectorAll('[data-course-name]'), input => Number(input.name.match(/_n(\d+)_name$/)?.[1] || 0)));
        const courseTotals = () => {
          let total = 0n, valid = true;
          list.querySelectorAll('[data-course-item]').forEach(item => {
            const input = item.querySelector('[data-course-weekly]');
            const result = annualHours(input.value, row.dataset.normWeekly, row.dataset.normAnnual);
            item.querySelector('[data-course-annual]').textContent = result === null ? '—' : result;
            input.setCustomValidity(result === null ? form.dataset.ratioError : '');
            const w = cents(input.value);
            if (w === null || result === null) valid = false;
            else total += w;
          });
          weekly.value = valid ? format(total) : '';
          weekly.readOnly = true;
          update();
        };
        if (marker && !marker.disabled) weekly.readOnly = true;
        if (add) add.addEventListener('click', () => {
          const firstWeekly = marker.disabled ? weekly.value : '0';
          marker.disabled = false;
          const clone = editor.querySelector('[data-course-template]').content.cloneNode(true);
          const token = `n${++next}`;
          clone.querySelector('[data-course-name]').name = `course_${editor.dataset.allocation}_${token}_name`;
          clone.querySelector('[data-course-weekly]').name = `course_${editor.dataset.allocation}_${token}_weekly`;
          clone.querySelector('[data-course-weekly]').value = firstWeekly;
          list.appendChild(clone);
          courseTotals();
          list.lastElementChild.querySelector('[data-course-name]').focus();
        });
        list.addEventListener('input', courseTotals);
        list.addEventListener('change', courseTotals);
        list.addEventListener('click', event => {
          const button = event.target.closest('[data-course-remove]');
          if (!button) return;
          button.closest('[data-course-item]').remove();
          marker.disabled = false;
          courseTotals();
        });
      }
      weekly.addEventListener('input', update);
      weekly.addEventListener('change', update);
    });
    // Display persisted values on load; loading alone never changes allocations.
    totals();
  });
  const page = document.querySelector('[data-study-position]');
  if (!page) return;
  const key = 'sm-study-position-v1:' + page.dataset.studyPosition;
  const capture = () => {
    try { sessionStorage.setItem(key, JSON.stringify({y:scrollY,at:Date.now()})); } catch (_) {}
  };
  page.addEventListener('submit', capture, true);
  addEventListener('pagehide', capture);
  const entry = performance.getEntriesByType('navigation')[0];
  let saved;
  try { saved = JSON.parse(sessionStorage.getItem(key)); } catch (_) {}
  const restore = saved && Date.now()-saved.at < 30*60*1000 &&
    (entry?.type === 'reload' || entry?.type === 'back_forward' || new URL(location.href).searchParams.has('notice'));
  requestAnimationFrame(() => {
    if (restore) scrollTo(0,saved.y);
    else if (location.hash === '#study-plan') document.getElementById('study-plan')?.focus({preventScroll:true});
  });
})();
