(function () {
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
  const headers = {'Content-Type': 'application/json'};
  if (csrf) headers['X-CSRF-Token'] = csrf;
  const esc = value => String(value ?? '—').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  async function load() {
    const response = await fetch('/api/system-health');
    const data = await response.json();
    document.getElementById('health-summary').className = 'health-summary ' + data.status;
    document.getElementById('health-summary').textContent = data.status === 'ready' ? 'System is ready' : 'System is degraded';
    document.getElementById('health-components').innerHTML = Object.entries(data.components).map(([name, item]) =>
      `<article class="health-card ${item.ok ? 'ok' : 'bad'}"><h3>${esc(name.replace('_',' '))}</h3><strong>${item.ok ? 'OK' : 'Needs attention'}</strong><pre>${esc(JSON.stringify(item, null, 2))}</pre></article>`
    ).join('');
    document.getElementById('failed-calls').innerHTML = data.failed_calls.length ? data.failed_calls.map(call =>
      `<div class="failed-call"><div><strong>#${call.id} ${esc(call.talkgroup_name)}</strong><br><span>${esc(call.last_error || call.transcription_state)}</span></div><button data-retry="${call.id}">Retry</button></div>`
    ).join('') : '<p>No failed calls.</p>';
  }
  document.addEventListener('click', async event => {
    const retry = event.target.closest('[data-retry]');
    const action = event.target.closest('[data-action]');
    if (!retry && !action) return;
    const status = document.getElementById('maintenance-status');
    try {
      const name = retry ? `calls/${retry.dataset.retry}/retry` : `maintenance/${action.dataset.action}`;
      const response = await fetch(`/api/${name}`, {method:'POST', headers, body:'{}'});
      if (action?.dataset.action === 'diagnostics' && response.ok) {
        const blob = await response.blob(); const link = document.createElement('a');
        link.href = URL.createObjectURL(blob); link.download = 'radioscribe-diagnostics.zip'; link.click(); URL.revokeObjectURL(link.href);
        status.textContent = 'Diagnostic bundle downloaded.'; return;
      }
      const data = await response.json(); if (!response.ok) throw new Error(data.error || 'Request failed');
      status.textContent = data.message; await load();
    } catch (error) { status.textContent = error.message; }
  });
  load().catch(error => { document.getElementById('health-summary').textContent = error.message; });
  setInterval(load, 15000);
}());
