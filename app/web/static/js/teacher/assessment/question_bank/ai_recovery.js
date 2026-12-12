/* Bounded, text-only tree editor. No HTML from generated content is interpreted. */
(() => {
  'use strict';
  const root = document.getElementById('qb-recovery-editor');
  if (!root) return;
  const form = document.getElementById('qb-recovery-form');
  const raw = document.getElementById('qb-recovery-json');
  const labels = JSON.parse(document.getElementById('qb-recovery-labels').textContent);
  let data = JSON.parse(document.getElementById('qb-recovery-data').textContent);
  const name = key => key.startsWith('/') ? key.slice(1).split('/').map(part => /^\d+$/.test(part) ? String(Number(part)+1) : labels[part] || part).join(' / ') : labels[key] || key;
  const el = (tag, text) => { const node = document.createElement(tag); if (text !== undefined) node.textContent = text; return node; };
  let sharedDisplays = [];
  let updateStatementConflict = () => {};
  let refreshErrorNavigation = () => {};
  const sync = () => { if (!raw.validationMessage) raw.value = JSON.stringify(data, null, 2); sharedDisplays.forEach(update => update()); renderPreview(); updateStatementConflict(); };
  const clone = value => JSON.parse(JSON.stringify(value));
  const button = (text, action) => { const node = el('button', text); node.type = 'button'; node.addEventListener('click', action); return node; };
  function renderValue(value, key, set, path, depth = 0) {
    if (depth > 30) throw new Error(labels.invalid);
    const fixed = path[0]==='source' && ['question_type','difficulty','max_score','learning_objective_ids'].includes(String(path[1]));
    if (fixed && value !== null && typeof value === 'object') {
      const line=el('p', name(String(key))+': '+JSON.stringify(value)); return line;
    }
    if (value !== null && typeof value === 'object') {
      const group = el('fieldset'); group.append(el('legend', name(String(key))));
      if (Array.isArray(value)) {
        value.forEach((child, index) => {
          const row = el('div');
          row.append(renderValue(child, String(index + 1), v => { value[index] = v; sync(); }, [...path, index], depth + 1));
          row.append(button(labels.remove, () => { value.splice(index, 1); sync(); render(); }));
          group.append(row);
        });
        group.append(button(labels.add, () => {
          if (value.length >= 100) return;
          value.push(value.length ? clone(value[value.length - 1]) : ''); sync(); render();
        }));
      } else {
        const entries=Object.entries(value);
        if(path.length===1) entries.sort(([a],[b]) => fieldRank(a)-fieldRank(b) || a.localeCompare(b,undefined,{numeric:true}));
        entries.forEach(([childKey, child]) => {
          if (path.length===1 && path[0]==='source' && childKey==='text' && Array.isArray(value.text_segments)) return;
          const row = el('div');
          row.append(renderValue(child, childKey, v => { value[childKey] = v; sync(); }, [...path, childKey], depth + 1));
          // Legacy text maps may include forbidden math fields. Removing such
          // a field is an explicit user edit, never an automatic repair.
          if (path.length === 1 && path[0] === 'translation' && childKey.startsWith('/')) {
            row.append(button(labels.remove, () => { delete value[childKey]; sync(); render(); }));
          }
          group.append(row);
        });
      }
      return group;
    }
    const label = el('label');
    const caption = el('span', name(String(key))); caption.className = 'qb-recovery__label-text'; label.append(caption);
    let control;
    if (typeof value === 'boolean') {
      control = el('select');
      [true, false].forEach(v => { const option = el('option', v ? labels.yes : labels.no); option.value = String(v); control.append(option); });
      control.value = String(value);
      control.addEventListener('change', () => set(control.value === 'true'));
    } else if (key === 'type' && ['text', 'latex'].includes(value)) {
      control = el('select');
      ['text', 'latex'].forEach(v => { const option = el('option', v); option.value = v; control.append(option); });
      control.value = value; control.addEventListener('change', () => set(control.value));
    } else {
      control = el('textarea'); control.value = value === null ? '' : String(value);
      control.rows = String(value || '').length > 100 ? 3 : 2;
      control.addEventListener('input', () => {
        if (typeof value === 'number') {
          const numeric = Number(control.value);
          control.setCustomValidity(control.value.trim() && Number.isFinite(numeric) ? '' : labels.invalid);
          if (Number.isFinite(numeric)) set(numeric);
        } else { set(control.value); }
      });
    }
    if (fixed) control.disabled = true;
    control.dataset.editorPath = '/' + path.map(part => String(part).replace(/~/g, '~0').replace(/\//g, '~1')).join('/');
    control.setAttribute('aria-label', path.map(part => name(String(part))).join(' / '));
    label.append(control);
    if (String(key).startsWith('/')) {
      const hint = el('span', String(key)); hint.className = 'qb-recovery__path'; label.append(hint);
    }
    return label;
  }
  // Human reading order must not depend on JSON key order in a diagnostic.
  const fieldOrder=['title','text_segments','text','instruction','content','answer_key','grading_settings','explanation','author_comment'];
  function fieldRank(key) { const first=key.startsWith('/')?key.split('/')[1]:key; const rank=fieldOrder.indexOf(first); return rank<0?fieldOrder.length:rank; }
  function renderPreview() {
    const preview=document.getElementById('qb-recovery-preview');
    if(!preview) return;
    preview.replaceChildren();
    const source=data.source;
    if(!source || typeof source!=='object') return;
    if(typeof source.title==='string'&&source.title.trim()) preview.append(el('h4',source.title));
    function segments(items, fallback='') {
      const line=el('div'); line.className='qb-recovery__preview-line';
      if(Array.isArray(items)&&items.length) {
        items.forEach(segment=>{
          if(!segment||typeof segment!=='object') return;
          if(segment.type==='gap') { line.append(el('span',' ['+String(segment.id||segment.gap_id||'…')+'] ')); return; }
          if(typeof segment.text!=='string') return;
          if(segment.type==='latex') {
            const math=el('math-field',segment.text);math.setAttribute('read-only','');math.setAttribute('tabindex','-1');
            line.append(math);
          } else { line.append(el('span',segment.text)); }
        });
      } else if(typeof fallback==='string') { line.append(el('span',fallback)); }
      return line;
    }
    preview.append(segments(source.text_segments,source.text));
    if(typeof source.instruction==='string'&&source.instruction.trim()) preview.append(el('p',source.instruction));
    const prose=new Set(['label','title','description','prompt','statement','meaning','definition','text','hint','caption']);
    function content(node,path=[],depth=0) {
      if(depth>30||!node||typeof node!=='object') return;
      if(Array.isArray(node)) {
        node.forEach((value,index)=>{
          const identifier=value&&typeof value==='object'&&(value.value||value.id);
          content(value,[...path,String(identifier||index+1)],depth+1);
        });return;
      }
      for(const [key,value] of Object.entries(node)) {
        if(key==='segments'&&Array.isArray(value)) {
          const block=el('div');block.className='qb-recovery__preview-item';
          if(path.length) block.append(el('strong',path.map(name).join(' / ')));
          block.append(segments(value));preview.append(block);
        } else if(prose.has(key)&&typeof value==='string'&&value.trim()) {
          const block=el('div');block.className='qb-recovery__preview-item';
          if(path.length) block.append(el('strong',path.map(name).join(' / ')));
          block.append(el('span',value));preview.append(block);
        } else if(value&&typeof value==='object') content(value,[...path,key],depth+1);
      }
    }
    content(source.content);
  }
  function renderAligned() {
    root.classList.add('qb-recovery__aligned');
    const mapMode = (() => {
      const keys = Object.keys(data.translation);
      return keys.some(key => key.startsWith('/') || key.startsWith('$.') || ['$prefix', '$suffix'].includes(key)) ||
        (!Object.hasOwn(data.translation, 'question_type') && !Object.hasOwn(data.translation, 'content') &&
          keys.every(key => typeof data.translation[key] === 'string'));
    })();
    const pointer = path => '/' + path.map(key => String(key).replace(/~/g, '~0').replace(/\//g, '~1')).join('/');
    function canonical(key) {
      if (key.startsWith('/') || ['$prefix', '$suffix'].includes(key)) return key;
      const value = key.startsWith('$.') ? key.slice(2) : key;
      if (!/^[A-Za-z_][A-Za-z_0-9]*(?:(?:\.[A-Za-z_][A-Za-z_0-9]*)|(?:\[[0-9]+\]))*$/.test(value)) return null;
      return pointer(value.match(/[A-Za-z_][A-Za-z_0-9]*|[0-9]+/g));
    }
    const used = new Set();
    const mapEntries = Object.keys(data.translation).map(key => ({key, path: canonical(key)}));
    // Do not choose between contradictory prose automatically. Keep both
    // visible and change only the two statement aliases after teacher selection.
    const conflictPanel = el('section');
    conflictPanel.className = 'qb-recovery__statement-conflict';
    conflictPanel.setAttribute('aria-label', labels.statementConflictTitle);
    root.append(conflictPanel);
    const statementEntries = path => mapEntries.filter(entry => entry.path === path);
    updateStatementConflict = () => {
      conflictPanel.replaceChildren(); conflictPanel.hidden = true;
      const segments = data.source.text_segments;
      if (!mapMode || !Array.isArray(segments) || segments.length !== 1 || segments[0]?.type !== 'text') return;
      const plain = statementEntries('/text');
      const segmented = statementEntries('/text_segments/0/text');
      if (!plain.length || !segmented.length) return;
      const plainValues = plain.map(entry => data.translation[entry.key]);
      const segmentValues = segmented.map(entry => data.translation[entry.key]);
      if (![...plainValues, ...segmentValues].every(value => typeof value === 'string') ||
          new Set(plainValues).size !== 1 || new Set(segmentValues).size !== 1) return;
      const alternatives = [segmentValues[0], plainValues[0]];
      if (alternatives[0] === alternatives[1]) return;
      plain.forEach(entry => used.add(entry.key));
      conflictPanel.hidden = false;
      conflictPanel.append(el('h3', labels.statementConflictTitle), el('p', labels.statementConflictHelp));
      const choices = el('div'); choices.className = 'qb-recovery__statement-choices';
      alternatives.forEach((value, index) => {
        const choice = el('div'); choice.className = 'qb-recovery__statement-choice';
        choice.append(el('h4', index ? labels.statementSecond : labels.statementFirst));
        const prose = el('p', value || labels.empty); prose.className = 'qb-recovery__statement-prose'; choice.append(prose);
        const use = button(index ? labels.useStatementSecond : labels.useStatementFirst, () => {
          if (raw.validationMessage) { raw.reportValidity(); return; }
          // Read the current editor, not a stale text captured before an edit.
          const currentValue = data.translation[(index ? plain : segmented)[0].key];
          if (currentValue !== value) { render(); return; }
          plain.forEach(entry => { delete data.translation[entry.key]; });
          segmented.forEach(entry => { data.translation[entry.key] = currentValue; });
          sync(); render();
          const notice = el('p', labels.statementResolved); notice.className = 'qb-recovery__notice';
          notice.setAttribute('role', 'status'); root.prepend(notice);
        });
        use.disabled = !value.trim(); choice.append(use); choices.append(choice);
      });
      conflictPanel.append(choices);
    };
    updateStatementConflict();
    function lookup(path) {
      if (mapMode) {
        const address = typeof path === 'string' ? path : pointer(path);
        const match = mapEntries.find(item => item.key === address) || mapEntries.find(item => item.path === address);
        if (!match) return {found: false};
        used.add(match.key);
        return {found: true, key: match.key, value: data.translation[match.key],
          set: value => { data.translation[match.key] = value; sync(); }};
      }
      let parent = data.translation;
      for (const key of path.slice(0, -1)) {
        if (!parent || typeof parent !== 'object' || !Object.hasOwn(parent, key)) return {found: false};
        parent = parent[key];
      }
      const key = path[path.length - 1];
      if (!parent || typeof parent !== 'object' || !Object.hasOwn(parent, key)) return {found: false};
      used.add(pointer(path));
      return {found: true, value: parent[key], set: value => { parent[key] = value; sync(); }};
    }
    function current(path) {
      let value = data.source;
      for (const key of path) value = value && typeof value === 'object' ? value[key] : undefined;
      return value;
    }
    function localizedMathValue(path, value) {
      if (path[path.length - 1] !== 'text' || current(path.slice(0, -1))?.type !== 'latex' || typeof value !== 'string') return value;
      const names = {ru: {true: 'истина', false: 'ложь'}, kk: {true: 'ақиқат', false: 'жалған'}, en: {true: 'true', false: 'false'}}[root.dataset.targetLanguage];
      if (!names) return value;
      const meanings = {ақиқат: 'true', истина: 'true', true: 'true', жалған: 'false', ложь: 'false', false: 'false'};
      return value.replace(/(^|[^\p{L}\p{N}_\\])(ақиқат|жалған|истина|ложь|true|false)(?![\p{L}\p{N}_])/giu,
        (match, prefix, word) => prefix + names[meanings[word.toLowerCase()]]);
    }
    function sharedNote(path) {
      return Array.isArray(path) && localizedMathValue(path, current(path)) !== current(path) ? labels.sharedBooleanMath : labels.shared;
    }
    function shared(value, key, path) {
      if (value !== null && typeof value === 'object') {
        const line = el('p');
        const update = () => { line.textContent = name(String(key)) + ': ' + JSON.stringify(current(path)); };
        sharedDisplays.push(update); update(); return line;
      }
      const label = el('label', name(String(key)));
      const select = typeof value === 'boolean' || (key === 'type' && ['text', 'latex'].includes(value));
      const control = el(select ? 'select' : 'textarea');
      if (select) {
        control.disabled = true;
        (typeof value === 'boolean' ? [true, false] : ['text', 'latex']).forEach(v => {
          const option = el('option', typeof v === 'boolean' ? (v ? labels.yes : labels.no) : v);
          option.value = String(v); control.append(option);
        });
      } else { control.readOnly = true; control.rows = 2; }
      control.setAttribute('aria-label', labels.shared + ' / ' + path.map(part => name(String(part))).join(' / '));
      const update = () => { const v = current(path); control.value = v === undefined || v === null ? '' : String(localizedMathValue(path, v)); };
      sharedDisplays.push(update); update();
      control.title = sharedNote(path);
      label.append(control);
      return label;
    }
    function row(left, right, path, leftActions = [], rightActions = [], common = false) {
      const pair = el('div'); pair.className = 'qb-recovery__pair'; pair.dataset.pair = typeof path === 'string' ? path : pointer(path);
      const cells = [el('div'), el('div')];
      cells.forEach((cell, index) => {
        cell.className = 'qb-recovery__cell' + (common && index === 1 ? ' qb-recovery__cell--shared' : '') + (leftActions.length || rightActions.length ? ' qb-recovery__cell--actions' : '');
        cell.dataset.languageLabel = index ? root.dataset.targetLabel || labels.translation : root.dataset.sourceLabel || labels.source;
        cell.lang = index ? root.dataset.targetLanguage || '' : root.dataset.sourceLanguage || '';
        const body = el('div'); body.className = 'qb-recovery__field'; body.append(index ? right : left); cell.append(body);
        if (leftActions.length || rightActions.length) {
          const actions = el('div'); actions.className = 'qb-recovery__field-actions';
          actions.append(...(index ? rightActions : leftActions)); cell.append(actions);
        }
        pair.append(cell);
      });
      if (common) { const note = el('small'); const updateNote = () => { note.textContent = sharedNote(path); }; sharedDisplays.push(updateNote); updateNote(); note.className = 'qb-recovery__pair-note'; pair.append(note); }
      return pair;
    }
    function translated(target, key, path, depth) {
      const node = renderValue(target.value, key, target.set,
        mapMode ? ['translation', target.key] : ['translation', ...path], depth);
      // Human labels match the source. Raw JSON addresses remain in advanced JSON.
      node.querySelectorAll('.qb-recovery__path').forEach(hint => hint.remove());
      return node;
    }
    function leaf(value, key, set, path, depth) {
      const left = renderValue(value, key, set, ['source', ...path], depth);
      const target = lookup(path);
      const parent = current(path.slice(0, -1));
      const proseKeys = new Set(['title', 'text', 'instruction', 'explanation', 'author_comment', 'label', 'description', 'prompt', 'statement', 'meaning', 'definition', 'hint', 'caption']);
      const missingProse = !target.found && typeof value === 'string' && /\p{L}/u.test(value) &&
        (proseKeys.has(String(key)) || path.includes('accepted_answers')) && !(key === 'text' && parent?.type === 'latex');
      let right;
      if (target.found) right = translated(target, key, path, depth);
      else if (missingProse) {
        right = el('div'); right.append(el('p', labels.translationMissing));
        if (mapMode) right.append(button(labels.addTranslation, () => { data.translation[pointer(path)] = ''; sync(); render(); }));
      } else right = shared(value, key, path);
      const actions = target.found && mapMode ? [button(labels.remove, () => { delete data.translation[target.key]; sync(); render(); })] : [];
      return row(left, right, path, [], actions, !target.found && !missingProse);
    }
    function virtual(key) {
      const target = lookup(key); if (!target.found) return null;
      const source = el('p', labels.sourceMissing);
      return row(source, translated(target, key, [], 0), key, [],
        [button(labels.remove, () => { delete data.translation[target.key]; sync(); render(); })]);
    }
    function walk(value, key, set, path, depth = 0) {
      if (depth > 30) throw new Error(labels.invalid);
      const fixed = path.length === 1 && ['question_type', 'difficulty', 'max_score', 'learning_objective_ids'].includes(String(key));
      if (value === null || typeof value !== 'object' || fixed) return leaf(value, key, set, path, depth);
      const group = el('fieldset'); group.className = 'qb-recovery__paired-group'; group.dataset.sourcePath = pointer(path); group.append(el('legend', name(String(key))));
      if (Array.isArray(value)) {
        if (mapMode && path.length === 1 && key === 'text_segments') { const before = virtual('$prefix'); if (before) group.append(before); }
        const other = !mapMode ? lookup(path) : {found: false};
        value.forEach((child, index) => {
          group.append(walk(child, String(index + 1), v => { value[index] = v; sync(); }, [...path, index], depth + 1));
          const actions = el('div'); actions.className = 'qb-recovery__pair-actions';
          const sourceActions = el('div'); sourceActions.append(button(labels.remove, () => { value.splice(index, 1); sync(); render(); })); actions.append(sourceActions);
          const targetActions = el('div');
          if (other.found && Array.isArray(other.value) && index < other.value.length) targetActions.append(button(labels.remove, () => { other.value.splice(index, 1); sync(); render(); }));
          actions.append(targetActions); group.append(actions);
        });
        if (other.found && Array.isArray(other.value)) {
          for (let i = value.length; i < other.value.length; i++) {
            const target = other.value[i];
            group.append(row(el('p', labels.sourceMissing), renderValue(target, String(i + 1), v => { other.value[i] = v; sync(); }, ['translation', ...path, i], depth + 1), [...path, i], [],
              [button(labels.remove, () => { other.value.splice(i, 1); sync(); render(); })]));
          }
        }
        const actions = el('div'); actions.className = 'qb-recovery__pair-actions';
        const sourceActions = el('div'); sourceActions.append(button(labels.add, () => { if (value.length >= 100) return; value.push(value.length ? clone(value[value.length - 1]) : ''); sync(); render(); })); actions.append(sourceActions);
        const targetActions = el('div');
        if (other.found && Array.isArray(other.value)) targetActions.append(button(labels.add, () => { if (other.value.length >= 100) return; other.value.push(other.value.length ? clone(other.value[other.value.length - 1]) : ''); sync(); render(); }));
        actions.append(targetActions); group.append(actions);
        if (mapMode && path.length === 1 && key === 'text_segments') { const after = virtual('$suffix'); if (after) group.append(after); }
      } else {
        const entries = Object.entries(value);
        if (!path.length) entries.sort(([a], [b]) => fieldRank(a) - fieldRank(b) || a.localeCompare(b, undefined, {numeric: true}));
        entries.forEach(([childKey, child]) => {
          if (!path.length && childKey === 'text' && Array.isArray(value.text_segments)) {
            return;
          }
          group.append(walk(child, childKey, v => { value[childKey] = v; sync(); }, [...path, childKey], depth + 1));
        });
        if (!mapMode) {
          const other = path.length ? lookup(path) : {found: true, value: data.translation};
          if (other.found && other.value && typeof other.value === 'object' && !Array.isArray(other.value)) {
            Object.entries(other.value).forEach(([childKey, child]) => {
              if (Object.hasOwn(value, childKey)) return;
              group.append(row(el('p', labels.sourceMissing), renderValue(child, childKey, v => { other.value[childKey] = v; sync(); }, ['translation', ...path, childKey], depth + 1), [...path, childKey]));
            });
          }
        }
      }
      return group;
    }
    const headings = el('div'); headings.className = 'qb-recovery__columns';
    headings.append(el('h3', root.dataset.sourceLabel || labels.source), el('h3', root.dataset.targetLabel || labels.translation)); root.append(headings);
    const body = walk(data.source, 'source', v => { data.source = v; sync(); }, []);
    body.classList.add('qb-recovery__paired-root'); body.firstElementChild.hidden = true; root.append(body);
    if (mapMode) {
      const extras = mapEntries.filter(entry => !used.has(entry.key));
      if (extras.length) {
        const group = el('fieldset'); group.className = 'qb-recovery__paired-group'; group.append(el('legend', labels.extraTranslation));
        extras.forEach(entry => {
          const control = renderValue(data.translation[entry.key], entry.key, v => { data.translation[entry.key] = v; sync(); }, ['translation', entry.key]);
          group.append(row(el('p', labels.sourceMissing), control, entry.key, [],
            [button(labels.remove, () => { delete data.translation[entry.key]; sync(); render(); })]));
        }); root.append(group);
      }
    }
  }
  function render() {
    renderPreview();
    root.replaceChildren();
    sharedDisplays = [];
    updateStatementConflict = () => {};
    root.classList.remove('qb-recovery__aligned');
    if (data.source && typeof data.source === 'object' && !Array.isArray(data.source) &&
        data.translation && typeof data.translation === 'object' && !Array.isArray(data.translation)) {
      renderAligned();
    } else {
      root.append(renderValue(data.source, 'source', v => { data.source = v; sync(); }, ['source']));
      if(!Object.hasOwn(data,'translation')) root.firstElementChild.style.gridColumn='1 / -1';
      if(Object.hasOwn(data,'translation')) root.append(renderValue(data.translation, 'translation', v => { data.translation = v; sync(); }, ['translation']));
    }
    refreshErrorNavigation();
  }
  document.getElementById('qb-recovery-apply').addEventListener('click', () => {
    const error = document.getElementById('qb-recovery-json-error');
    try {
      if (raw.value.length > 2000000) throw new Error();
      const candidate = JSON.parse(raw.value);
      if (!candidate || typeof candidate !== 'object' || !candidate.source || (Object.hasOwn(data,'translation') && !candidate.translation)) throw new Error();
      data = candidate; render(); error.textContent = ''; raw.setCustomValidity('');
    } catch (_) { error.textContent = labels.invalid; raw.setCustomValidity(labels.invalid); }
  });
  // Keep unapplied advanced edits visible rather than silently overwriting them.
  raw.addEventListener('input', () => raw.setCustomValidity(labels.invalid));
  form.addEventListener('submit', () => { if (!raw.validationMessage) sync(); });
  // Error messages contain field addresses, not executable selectors/paths.
  // Resolve only known address syntaxes against controls already in this editor.
  const errorMessage = typeof labels.validationError === 'string' ? labels.validationError : '';
  const errorBox = document.getElementById('qb-recovery-error');
  const jumpButton = document.getElementById('qb-recovery-jump');
  const locationHint = document.getElementById('qb-recovery-error-location');
  let errorDestination = null;
  function errorAddress(message) {
    if (message.includes('Conflicting plain and segmented statement translations.')) return {kind: 'statement', side: 'translation'};
    const isTranslation = /Bilingual question|Перевод|translation|translated|Protected field changed|Unknown translation field/i.test(message);
    let address = message.match(/(?:Поле:\s*|(?:Missing translated text field|Protected field changed|Unknown translation field|Conflicting translation field aliases):\s*)([A-Za-z0-9_.$\[\]\/~:-]+)/)?.[1];
    if (!address) address = message.match(/questions\[[0-9]+\]\.([A-Za-z_][A-Za-z0-9_.\[\]]*)/)?.[1];
    if (!address || address.length > 400) return {kind: 'editor'};
    address = address.replace(/\.$/, '');
    let parts;
    if (address.startsWith('/')) {
      parts = address.slice(1).split('/').map(part => part.replace(/~1/g, '/').replace(/~0/g, '~'));
    } else {
      address = address.replace(/^\$\./, '');
      if (!/^[A-Za-z_][A-Za-z_0-9]*(?:(?:\.[A-Za-z_0-9]+)|(?:\[[0-9]+\]))*$/.test(address)) return {kind: 'editor'};
      parts = address.match(/[A-Za-z_][A-Za-z_0-9]*|[0-9]+/g);
    }
    if (!parts?.length || parts.some(part => !part || part.length > 100)) return {kind: 'editor'};
    const path = '/' + parts.map(part => part.replace(/~/g, '~0').replace(/\//g, '~1')).join('/');
    const fieldLabel = parts.map(part => /^\d+$/.test(part) ? String(Number(part) + 1) : labels[part] || part).join(' / ');
    return {kind: 'field', path, fieldLabel, side: isTranslation ? 'translation' : 'source'};
  }
  const parsedError = errorMessage ? errorAddress(errorMessage) : null;
  const errorControls = container => [...container.querySelectorAll('textarea,select,input:not([type=hidden]),button')]
    .filter(control => !control.disabled && !control.readOnly && !control.closest('[hidden]'));
  function clearErrorMarks() {
    root.classList.remove('qb-recovery__error-target');
    root.querySelectorAll('.qb-recovery__error-target').forEach(node => node.classList.remove('qb-recovery__error-target'));
    root.querySelectorAll('[data-qb-invalid]').forEach(control => {
      if (control.dataset.qbInvalid === 'added') control.removeAttribute('aria-invalid');
      const described = (control.getAttribute('aria-describedby') || '').split(/\s+/).filter(id => id && id !== 'qb-recovery-field-error');
      if (described.length) control.setAttribute('aria-describedby', described.join(' ')); else control.removeAttribute('aria-describedby');
      delete control.dataset.qbInvalid;
    });
    document.getElementById('qb-recovery-field-error')?.remove();
  }
  function resolveErrorDestination() {
    if (!parsedError) return null;
    if (parsedError.kind === 'statement') {
      const panel = root.querySelector('.qb-recovery__statement-conflict:not([hidden])');
      if (panel) return {element: panel, control: errorControls(panel)[0], label: labels.statementConflictTitle};
    }
    if (parsedError.kind === 'field') {
      const pairs = [...root.querySelectorAll('[data-pair]')];
      let row = pairs.find(node => node.dataset.pair === parsedError.path);
      if (!row && parsedError.path === '/text') row = pairs.find(node => node.dataset.pair.startsWith('/text_segments/'));
      if (!row) row = pairs.find(node => node.dataset.pair.startsWith(parsedError.path + '/'));
      if (row) {
        const cells = [...row.children].filter(node => node.classList.contains('qb-recovery__cell'));
        const cell = cells[parsedError.side === 'translation' ? 1 : 0] || row;
        return {element: cell, control: errorControls(cell)[0], label: parsedError.fieldLabel};
      }
      const path = '/' + parsedError.side + parsedError.path;
      const control = [...root.querySelectorAll('[data-editor-path]')].find(node => node.dataset.editorPath === path);
      if (control) return {element: control.closest('label') || control, control, label: parsedError.fieldLabel};
      const group = [...root.querySelectorAll('[data-source-path]')].find(node => node.dataset.sourcePath === parsedError.path);
      if (group) return {element: group, control: errorControls(group)[0], label: parsedError.fieldLabel};
    }
    return {element: root, control: null, label: null};
  }
  function jumpToError() {
    errorDestination = resolveErrorDestination();
    if (!errorDestination) return;
    const {element, control} = errorDestination;
    for (let parent = element.parentElement; parent; parent = parent.parentElement) if (parent.tagName === 'DETAILS') parent.open = true;
    element.classList.add('qb-recovery__error-target');
    if (control) control.focus({preventScroll: true});
    else { element.tabIndex = -1; element.focus({preventScroll: true}); }
    (control || element).scrollIntoView({block: 'center', behavior: 'auto'});
  }
  refreshErrorNavigation = () => {
    clearErrorMarks(); errorDestination = resolveErrorDestination();
    if (!errorBox || !jumpButton || !errorDestination) return;
    jumpButton.hidden = false;
    jumpButton.textContent = errorDestination.label ? labels.jumpToError + ': ' + errorDestination.label : labels.jumpToEditor;
    locationHint.hidden = false;
    locationHint.textContent = errorDestination.label ? labels.errorField + ': ' + errorDestination.label : labels.errorFieldUnknown;
    if (errorDestination.label) {
      errorDestination.element.classList.add('qb-recovery__error-target');
      const hint = el('p', errorMessage.includes('Перевод должен сохранять числа и формулы') ? labels.compareNumbersAndFormulas : labels.errorHere);
      hint.id = 'qb-recovery-field-error'; hint.className = 'qb-recovery__field-error';
      (errorDestination.element.closest('.qb-recovery__pair') || errorDestination.element).append(hint);
      const control = errorDestination.control;
      if (control) {
        control.dataset.qbInvalid = control.hasAttribute('aria-invalid') ? 'existing' : 'added';
        control.setAttribute('aria-invalid', 'true');
        control.setAttribute('aria-describedby', [...new Set((control.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean).concat(hint.id))].join(' '));
      }
    }
  };
  jumpButton?.addEventListener('click', jumpToError);
  render();
  // One automatic jump on page load; typing/structural edits never steal focus.
  if (errorMessage && errorDestination?.label) requestAnimationFrame(() => requestAnimationFrame(jumpToError));
})();
