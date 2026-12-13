/* Bind mutations to the school shown when the page was rendered. */
(() => {
  'use strict';
  const banner = document.querySelector('[data-school-support-token]');
  if (!banner) return;
  const token = banner.dataset.schoolSupportToken;
  const scoped = path => ['/planning/school','/staff/school','/education','/school-admin','/staff/tasks','/staff/reviews','/staff/assessment','/assessment/work-plans','/assessment/work-assignments','/assessment/diagnostics','/planning/data/school','/planning/data/month','/planning/data/preview','/planning/data/operations'].some(p => path === p || path.startsWith(p + '/'));
  const eligible = url => { try { const u = new URL(url, location.href); return u.origin === location.origin && scoped(u.pathname); } catch { return false; } };
  function bind(form) {
    if ((form.method || 'get').toLowerCase() === 'get' || !eligible(form.action || location.href)) return;
    let input = form.querySelector('input[name="school_support_token"]');
    if (!input) { input = document.createElement('input'); input.type = 'hidden'; input.name = 'school_support_token'; form.appendChild(input); }
    if (input.value !== token) input.value = token;
  }
  document.querySelectorAll('form').forEach(bind);
  document.addEventListener('submit', e => { if (e.target instanceof HTMLFormElement) bind(e.target); }, true);
  document.addEventListener('formdata', e => { if (eligible(e.target.action || location.href)) e.formData.set('school_support_token', token); }, true);
  new MutationObserver(records => records.forEach(r => r.addedNodes.forEach(n => {
    if (n.nodeType !== 1) return;
    if (n.matches('form')) bind(n);
    n.querySelectorAll('form').forEach(bind);
  }))).observe(document.body, {childList:true,subtree:true});
  const originalFetch = window.fetch;
  window.fetch = function(input, init) {
    const url = input instanceof Request ? input.url : input;
    if (!eligible(url)) return originalFetch.call(this, input, init);
    const headers = new Headers(init?.headers || (input instanceof Request ? input.headers : undefined));
    headers.set('X-School-Support-Token', token);
    return originalFetch.call(this, input, {...init, headers});
  };
  const open = XMLHttpRequest.prototype.open, send = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(method, url, ...args) { this.__schoolSupport = eligible(url); return open.call(this, method, url, ...args); };
  XMLHttpRequest.prototype.send = function(body) { if (this.__schoolSupport) this.setRequestHeader('X-School-Support-Token', token); return send.call(this, body); };
})();
