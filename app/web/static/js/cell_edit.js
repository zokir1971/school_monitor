// Cell saves must finish before a full row editor reads its revision.
(function () {
  const meta = document.getElementById('page-meta');
  const schoolPlanId = meta?.dataset.schoolPlanId;
  const directionId = meta?.dataset.directionId;
  if (!schoolPlanId || !directionId) return;

  const NON_EDITABLE_FIELDS = new Set(['no']);
  const IGNORE_CLICK_SELECTOR = 'button, a, input, select, textarea, label, .icon-btn, [data-no-edit], [data-modal-close]';
  const pending = new Map();
  const failed = new Set();
  let navigationPending = false;
  let notice;
  const kk = ['kk', 'kz'].includes(document.documentElement.lang.toLowerCase());
  const messages = kk ? {
    saving: 'Өзгерістер сақталуда. Өңдеу бетінің ашылуын күтіңіз…',
    error: 'Сақтауды растау мүмкін болмады. Өңдеу беті ашылмады. Енгізілген мәтін ұяшықта қалды; сақтауды қайталаңыз.',
    popup: 'Жаңа қойынды ашылмады. Өңдеу сілтемесін қайта басыңыз.'
  } : {
    saving: 'Сохраняем изменения. Дождитесь открытия редактора…',
    error: 'Не удалось подтвердить сохранение. Редактор не открыт. Введённый текст оставлен в ячейке; повторите сохранение.',
    popup: 'Новая вкладка не открылась. Нажмите ссылку редактирования ещё раз.'
  };

  function notify(state) {
    if (!notice) {
      notice = document.createElement('div');
      notice.className = 'cell-save-notice';
      notice.setAttribute('aria-live', 'polite');
      document.body.append(notice);
    }
    notice.dataset.state = state || '';
    notice.hidden = !state;
    notice.setAttribute('role', state === 'error' ? 'alert' : 'status');
    notice.textContent = messages[state] || '';
  }

  function editable(target) {
    const textEl = target.closest?.('.cell__text');
    const cell = textEl?.closest('.cell');
    if (!cell || !cell.dataset.field || NON_EDITABLE_FIELDS.has(cell.dataset.field)) return null;
    return {cell, textEl};
  }

  function enterEditMode(cell, textEl) {
    if (navigationPending || pending.has(textEl) || textEl.isContentEditable) return;
    // A failed request has not established a new server baseline.
    if (!failed.has(textEl)) textEl.dataset.originalValue = textEl.textContent ?? '';
    textEl.contentEditable = 'true';
    textEl.focus();
    const range = document.createRange();
    range.selectNodeContents(textEl);
    range.collapse(false);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    cell.classList.add('cell--editing');
  }

  async function saveCell(cell, textEl) {
    const value = (textEl.textContent ?? '').trim();
    const original = (textEl.dataset.originalValue ?? '').trim();
    if (value === original) {
      failed.delete(textEl);
      cell.classList.remove('cell--error');
      if (!failed.size && !navigationPending) notify();
      return true;
    }
    cell.classList.remove('cell--error', 'cell--saved');
    cell.classList.add('cell--saving');
    const payload = {
      kind: cell.dataset.kind,
      content_language: document.documentElement.lang,
      expected_value: original,
      row_id: Number(cell.dataset.rowId),
      field: cell.dataset.field,
      value,
      school_plan_id: Number(schoolPlanId),
      direction_id: Number(directionId)
    };
    try {
      const response = await fetch('/api/cell', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest'},
        body: JSON.stringify(payload)
      });
      if (!response.ok) throw new Error('Cell save HTTP ' + response.status);
      textEl.dataset.originalValue = value;
      textEl.textContent = value;
      failed.delete(textEl);
      cell.classList.add('cell--saved');
      setTimeout(() => cell.classList.remove('cell--saved'), 800);
      if (!failed.size && !navigationPending) notify();
      return true;
    } catch (error) {
      // Keep the teacher's input; never turn an unacknowledged write into a baseline.
      failed.add(textEl);
      cell.classList.add('cell--error');
      notify('error');
      console.error('cell_edit.js: save not confirmed', error);
      return false;
    } finally {
      cell.classList.remove('cell--saving');
    }
  }

  function finishEdit(cell, textEl, retry = false) {
    if (pending.has(textEl)) return pending.get(textEl);
    if (!textEl.isContentEditable && !retry) return Promise.resolve(true);
    textEl.contentEditable = 'false';
    cell.classList.remove('cell--editing');
    const promise = saveCell(cell, textEl).finally(() => pending.delete(textEl));
    pending.set(textEl, promise);
    return promise;
  }

  document.addEventListener('click', event => {
    if (event.target.closest(IGNORE_CLICK_SELECTOR)) return;
    const cell = event.target.closest('.cell');
    const textEl = cell?.querySelector('.cell__text');
    if (!cell || !textEl || !cell.dataset.field || NON_EDITABLE_FIELDS.has(cell.dataset.field)) return;
    enterEditMode(cell, textEl);
  });

  document.addEventListener('keydown', event => {
    const info = editable(event.target);
    if (!info || !info.textEl.isContentEditable) return;
    const {cell, textEl} = info;
    if (event.key === 'Escape') {
      event.preventDefault();
      textEl.textContent = textEl.dataset.originalValue ?? '';
      textEl.contentEditable = 'false';
      failed.delete(textEl);
      cell.classList.remove('cell--editing', 'cell--error');
      if (!failed.size) notify();
    } else if (event.key === 'Enter') {
      event.preventDefault();
      textEl.blur();
    }
  });

  document.addEventListener('focusout', event => {
    const info = editable(event.target);
    if (info) finishEdit(info.cell, info.textEl);
  });

  async function openEditor(event) {
    const link = event.target.closest?.('a.row-edit-link');
    if (!link || event.defaultPrevented || event.altKey || ![0, 1].includes(event.button)) return;
    if (event.type === 'click' && event.button !== 0) return;
    const active = [...document.querySelectorAll('.cell .cell__text')].filter(el => el.isContentEditable);
    if (!navigationPending && !pending.size && !failed.size && !active.length) return;
    // Capture also runs before the link's own stopPropagation handler.
    event.preventDefault();
    event.stopImmediatePropagation();
    if (navigationPending) return;
    navigationPending = true;
    const newTab = event.button === 1 || event.ctrlKey || event.metaKey || event.shiftKey || link.target === '_blank';
    const destination = newTab ? window.open('about:blank', '_blank') : null;
    if (newTab && !destination) {
      navigationPending = false;
      notify('popup');
      return;
    }
    if (destination) destination.opener = null;
    link.setAttribute('aria-busy', 'true');
    notify('saving');
    try {
      for (const textEl of active) {
        const info = editable(textEl);
        if (info) finishEdit(info.cell, textEl);
      }
      for (const textEl of failed) {
        const info = editable(textEl);
        if (info) finishEdit(info.cell, textEl, true);
      }
      const results = await Promise.all([...pending.values()]);
      if (!results.every(Boolean) || failed.size) {
        if (destination) destination.close();
        notify('error');
        return;
      }
      if (destination) destination.location.replace(link.href);
      else window.location.assign(link.href);
    } finally {
      navigationPending = false;
      link.removeAttribute('aria-busy');
    }
  }
  document.addEventListener('click', openEditor, true);
  document.addEventListener('auxclick', openEditor, true);
})();
