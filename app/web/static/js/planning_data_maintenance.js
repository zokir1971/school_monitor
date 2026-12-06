(() => {
  const page = document.querySelector('[data-maintenance-state]');
  if (!page) return;
  const storageKey = 'maintenance-scroll:' + location.pathname;
  try {
    const value = sessionStorage.getItem(storageKey);
    if (value !== null) {
      sessionStorage.removeItem(storageKey);
      requestAnimationFrame(() => scrollTo(0, Number(value) || 0));
    }
  } catch (_) { /* Storage may be unavailable; polling still works. */ }
  if (!['preparing', 'queued', 'running'].includes(page.dataset.maintenanceState)) return;
  const elapsed = page.querySelector('[data-wait-elapsed]');
  const started = Date.now();
  const updateElapsed = () => { if (elapsed) elapsed.textContent = String(Math.floor((Date.now() - started) / 1000)); };
  const clock = elapsed ? setInterval(updateElapsed, 1000) : null;
  let timer = null;
  let pending = false;
  let reloading = false;
  const schedule = (delay) => {
    clearTimeout(timer);
    if (!reloading) timer = setTimeout(poll, delay);
  };
  const poll = async () => {
    if (pending || reloading) return;
    clearTimeout(timer);
    if (document.visibilityState === 'hidden') { schedule(4000); return; }
    pending = true;
    let delay = 4000;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(page.dataset.statusUrl, {
        headers: {'Accept': 'application/json'}, cache: 'no-store',
        credentials: 'same-origin', signal: controller.signal
      });
      if (!response.ok) { delay = 10000; return; }
      const data = await response.json();
      if (typeof data.state !== 'string' || !Array.isArray(data.items)) throw new Error('Invalid status');
      page.querySelector('[data-job-state]').textContent = data.label;
      page.querySelector('[data-job-done]').textContent = data.done;
      page.querySelector('[data-job-failed]').textContent = data.failed;
      if (data.state !== page.dataset.maintenanceState) {
        try { sessionStorage.setItem(storageKey, String(scrollY)); } catch (_) { /* Keep going. */ }
        if (clock !== null) clearInterval(clock);
        reloading = true;
        location.reload();
        return;
      }
      for (const item of data.items) {
        const cell = page.querySelector('[data-item="' + item.id + '"] [data-item-state]');
        if (cell) cell.textContent = item.label;
      }
    } catch (_) {
      delay = 10000;
    } finally {
      clearTimeout(timeout);
      pending = false;
      if (!reloading) schedule(delay);
    }
  };
  const resume = () => { updateElapsed(); if (document.visibilityState !== 'hidden') return poll(); };
  document.addEventListener('visibilitychange', resume);
  window.addEventListener('focus', resume);
  window.addEventListener('pageshow', resume);
  schedule(1000);
})();
