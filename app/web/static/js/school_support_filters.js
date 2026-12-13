/* Territory filters only change the GET list, never the active school session. */
(() => {
  'use strict';
  const form = document.querySelector('[data-support-filters]');
  if (!form) return;
  const region = form.querySelector('[data-filter-region]');
  const district = form.querySelector('[data-filter-district]');
  const school = form.querySelector('[data-filter-school]');
  const submit = () => { if (typeof form.requestSubmit === 'function') form.requestSubmit(); else form.submit(); };
  const reset = select => {
    const first = select.options[0];
    select.replaceChildren(first);
    select.value = '';
  };
  function resetSchool() {
    reset(school);
    school.disabled = true;
    school.options[0].textContent = school.options[0].dataset.waitLabel;
  }
  region.addEventListener('change', () => { reset(district); resetSchool(); submit(); });
  district.addEventListener('change', () => { resetSchool(); submit(); });
  school.addEventListener('change', submit);
})();
