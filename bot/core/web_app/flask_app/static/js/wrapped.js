(() => {
  const server = document.getElementById('wrappedServer');
  const year = document.getElementById('wrappedYear');
  const release = document.getElementById('wrappedRelease');
  const status = document.getElementById('releaseStatus');
  const message = document.getElementById('wrappedMessage');
  const metrics = document.getElementById('wrappedMetrics');
  const chart = document.getElementById('wrappedChart');
  const menu = document.querySelector('[data-wrapped-menu]');
  function setMenu(open) {
    document.body.classList.toggle('sidebar-open', open);
    menu.setAttribute('aria-expanded', String(open));
  }
  menu.addEventListener('click', () => setMenu(!document.body.classList.contains('sidebar-open')));
  document.querySelector('[data-wrapped-scrim]').addEventListener('click', () => setMenu(false));
  const format = value => new Intl.NumberFormat('de-DE', {maximumFractionDigits: 0}).format(Number(value) || 0);
  const duration = seconds => `${format(Math.floor((Number(seconds) || 0) / 3600))} Std.`;
  let loaded = null;
  let requestId = 0;
  const selection = () => ({server_id: server.value, year: Number(year.value)});
  function render(data) {
    const t = data.totals || {};
    const items = [
      ['Nachrichten', format(t.messages)], ['Aktive Nutzer', format(data.active_users)],
      ['Voice-Zeit', duration(t.voice_seconds)], ['Reaktionen', format(t.reactions_given)],
      ['Bot-Befehle', format(t.commands_used)], ['Medien', format(t.attachments)],
      ['Neue Mitglieder', format(t.members_joined)], ['Austritte', format(t.members_left)],
    ];
    metrics.replaceChildren(...items.map(([label, value]) => {
      const card = document.createElement('div');
      card.className = 'wrapped-metric';
      const strong = document.createElement('strong');
      const caption = document.createElement('span');
      strong.textContent = value;
      caption.textContent = label;
      card.append(strong, caption);
      return card;
    }));
    const values = Array.from({length: 12}, (_, i) =>
      Number((data.months || []).find(m => Number(m.month) === i + 1)?.messages) || 0);
    const max = Math.max(1, ...values);
    const names = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez'];
    chart.replaceChildren(...values.map((value, i) => {
      const bar = document.createElement('div');
      bar.className = 'wrapped-bar';
      bar.title = `${names[i]}: ${format(value)} Nachrichten`;
      const fill = document.createElement('i');
      fill.style.height = `${Math.max(2, 150 * value / max)}px`;
      const label = document.createElement('span');
      label.textContent = names[i];
      bar.append(fill, label);
      return bar;
    }));
    status.textContent = data.released_at
      ? 'Freigegeben. Mitglieder können /wrapped start verwenden.'
      : 'Noch nicht freigegeben. Nach dem Start können Mitglieder /wrapped start verwenden.';
    release.disabled = Boolean(data.released_at);
  }
  async function load() {
    const id = ++requestId;
    loaded = null;
    release.disabled = true;
    message.textContent = '';
    metrics.replaceChildren();
    chart.replaceChildren();
    status.textContent = 'Status wird geladen …';
    if (!year.reportValidity()) return;
    const current = selection();
    try {
      const response = await fetch('/api/wrapped/overview?' + new URLSearchParams(current));
      const data = await response.json();
      if (id !== requestId) return;
      if (!response.ok) throw new Error(data.error || 'Laden fehlgeschlagen.');
      loaded = current;
      render(data);
    } catch (error) {
      if (id !== requestId) return;
      status.textContent = 'Status nicht verfügbar.';
      message.textContent = error.message;
    }
  }
  release.addEventListener('click', async () => {
    if (!loaded || !await window.botConfirm(`Wrapped ${loaded.year} für alle Mitglieder dieses Servers freigeben?`, {
      title: 'Wrapped freigeben', confirmText: 'Jetzt freigeben', danger: true,
    })) return;
    const current = loaded;
    release.disabled = true;
    try {
      const response = await fetch('/api/wrapped/release', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(current),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Start fehlgeschlagen.');
      await load();
      message.textContent = 'Wrapped wurde freigegeben.';
    } catch (error) {
      message.textContent = error.message;
      if (loaded === current) release.disabled = false;
    }
  });
  server.addEventListener('change', load);
  year.addEventListener('change', load);
  document.getElementById('wrappedRefresh').addEventListener('click', load);
  load();
})();
