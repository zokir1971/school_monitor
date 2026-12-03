(() => {
  'use strict';
  document.querySelectorAll('[data-manual-group-count]').forEach(select => {
    const update = () => {
      const count = Number(select.value);
      for (const member of select.form?.elements || []) {
        if (!member.matches('[data-manual-group-member]')) continue;
        for (const option of member.options) { option.disabled = Number(option.value) > count; option.hidden = option.disabled; }
        if (count === 1) member.value = '1';
        else if (Number(member.value) > count) member.value = '';
      }
    };
    select.addEventListener('change',update);update();
  });
})();
