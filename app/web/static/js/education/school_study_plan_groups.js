/* Selection belongs to one compatible group; other groups are never changed. */
(() => {
  'use strict';
  document.querySelectorAll('[data-study-group-picker]').forEach(form => {
    const all = form.querySelector('[data-study-select-all]');
    const classes = Array.from(form.querySelectorAll('input[name^="class_"]'));
    if (!all) return;
    const refresh = () => {
      const count = classes.filter(input => input.checked).length;
      all.checked = classes.length > 0 && count === classes.length;
      all.indeterminate = count > 0 && count < classes.length;
    };
    all.addEventListener('change', () => {
      classes.forEach(input => { input.checked = all.checked; });
      refresh();
    });
    classes.forEach(input => input.addEventListener('change', refresh));
    refresh();
  });
})();

/* Remember the directory viewport, not the editor viewport. No URL redirection is accepted. */
(() => {
  'use strict';
  const prefix = 'sm-study-directory-v1:';
  const read = key => { try { return JSON.parse(sessionStorage.getItem(key)); } catch (_) { return null; } };
  const write = (key, value) => { try { sessionStorage.setItem(key, JSON.stringify(value)); } catch (_) {} };
  document.querySelectorAll('[data-study-directory-return]').forEach(link => {
    link.addEventListener('click', () => {
      const key = prefix + link.dataset.studyDirectoryReturn;
      const saved = read(key);
      if (saved) write(key, {...saved, returning:true});
    });
  });
  const page = document.querySelector('[data-study-directory]');
  if (!page) return;
  const key = prefix + page.dataset.studyDirectory;
  const capture = target => {
    let row = target?.closest?.('[id^="study-class-"]');
    if (!row) {
      const form = target?.closest?.('[data-study-group-picker]');
      const checked = form?.querySelector('input[name^="class_"]:checked');
      if (checked) row = document.getElementById('study-class-' + checked.name.slice(6));
    }
    write(key, {y:scrollY, at:Date.now(), anchor:row?.id || '', offset:row?.getBoundingClientRect().top ?? null, returning:false});
  };
  page.addEventListener('click', event => {
    if (event.target.closest('a[href*="/study-plans/group?"]')) capture(event.target);
  }, true);
  page.addEventListener('submit', event => {
    if (event.target.matches('[data-study-group-picker]')) capture(event.target);
  }, true);
  const saved = read(key);
  if (!saved?.returning || !Number.isFinite(saved.y) || Date.now() - saved.at > 3600000) return;
  write(key, {...saved, returning:false});
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const row = /^study-class-\d+$/.test(saved.anchor || '') ? document.getElementById(saved.anchor) : null;
    if (row && Number.isFinite(saved.offset)) scrollTo(0, Math.max(0, scrollY + row.getBoundingClientRect().top - saved.offset));
    else scrollTo(0, saved.y);
  }));
})();
