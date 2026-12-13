(() => {
  'use strict';
  const form = document.querySelector('[data-new-plan-form]');
  if (!form) return;
  const year = form.querySelector('[data-new-plan-year]');
  const panel = form.querySelector('[data-year-confirmation]');
  const confirmation = form.querySelector('[data-confirm-year]');
  if (!year || !panel || !confirmation || !form.dataset.currentYear) return;
  const update = (changed) => {
    if (changed) confirmation.checked = false;
    const normalized = year.value.trim().replace(/[–—]/g, '-');
    const otherYear = /^[0-9]{4}-[0-9]{4}$/.test(normalized) && normalized !== form.dataset.currentYear;
    panel.hidden = !otherYear;
    confirmation.disabled = !otherYear;
    confirmation.required = otherYear;
    if (!otherYear) confirmation.checked = false;
  };
  year.addEventListener('input', () => update(true));
  year.addEventListener('change', () => update(true));
  update(false);
})();
