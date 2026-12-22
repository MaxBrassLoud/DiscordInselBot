(() => {
  const server = document.getElementById('wrappedServer');
  const year = document.getElementById('wrappedYear');
  const release = document.getElementById('wrappedRelease');
  const status = document.getElementById('releaseStatus');
  const message = document.getElementById('wrappedMessage');
  const metrics = document.getElementById('wrappedMetrics');
  const chart = document.getElementById('wrappedChart');
  const person = document.getElementById('wrappedPerson');
  const dailyMetric = document.getElementById('wrappedDailyMetric');
  const dailyChart = document.getElementById('wrappedDailyChart');
  const dailyCaption = document.getElementById('wrappedDailyCaption');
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
  let dailyRequestId = 0;
  let dailyRows = [];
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
  function renderDaily() {
    const voice = dailyMetric.value === 'voice_seconds';
    const recorded = new Map(dailyRows.map(row => [String(row.activity_date || ''), row]));
    const selectedYear = Number(year.value);
    const firstDay = new Date(Date.UTC(selectedYear, 0, 1));
    const lastDay = selectedYear === new Date().getFullYear()
      ? new Date() : new Date(Date.UTC(selectedYear, 11, 31));
    const values = [];
    for (const cursor = new Date(firstDay); cursor <= lastDay; cursor.setUTCDate(cursor.getUTCDate() + 1)) {
      const date = cursor.toISOString().slice(0, 10);
      const row = recorded.get(date) || {};
      values.push({date, raw: Number(row[voice ? 'voice_seconds' : 'messages']) || 0});
    }
    const max = Math.max(1, ...values.map(row => row.raw));
    dailyChart.replaceChildren(...values.map(({date, raw}) => {
      const bar = document.createElement('div');
      bar.className = 'wrapped-day-bar';
      const amount = voice ? `${(raw / 3600).toFixed(1)} Std.` : `${format(raw)} Nachrichten`;
      bar.title = `${date}: ${amount}`;
      const fill = document.createElement('i');
      fill.style.height = `${Math.max(2, 130 * raw / max)}px`;
      fill.setAttribute('aria-hidden', 'true');
      const label = document.createElement('span');
      label.textContent = date.slice(5);
      bar.append(fill, label);
      return bar;
    }));
    const activeDays = dailyRows.filter(row => Number(row.messages) || Number(row.voice_seconds)).length;
    dailyCaption.textContent = `${person.value ? `Person ${person.value}` : 'Gesamter Klan'} · ${activeDays} aktive Tage · Balken zeigen ${voice ? 'Voice-Stunden' : 'Nachrichten'} pro Kalendertag.`;
  }
  async function loadDaily() {
    const id = ++dailyRequestId;
    dailyCaption.textContent = 'Tageswerte werden geladen …';
    dailyChart.replaceChildren();
    const current = selection();
    if (person.value) current.user_id = person.value;
    try {
      const response = await fetch('/api/wrapped/daily?' + new URLSearchParams(current));
      const data = await response.json();
      if (id !== dailyRequestId) return;
      if (!response.ok) throw new Error(data.error || 'Tageswerte konnten nicht geladen werden.');
      dailyRows = data.days || [];
      renderDaily();
    } catch (error) {
      if (id !== dailyRequestId) return;
      dailyCaption.textContent = error.message;
    }
  }
  async function load() {
    const id = ++requestId;
    loaded = null;
    release.disabled = true;
    message.textContent = '';
    metrics.replaceChildren();
    chart.replaceChildren();
    dailyChart.replaceChildren();
    status.textContent = 'Status wird geladen …';
    if (!year.reportValidity()) return;
    const current = selection();
    try {
      const [response, peopleResponse] = await Promise.all([
        fetch('/api/wrapped/overview?' + new URLSearchParams(current)),
        fetch('/api/wrapped/users?' + new URLSearchParams(current)),
      ]);
      const data = await response.json();
      const peopleData = await peopleResponse.json();
      if (id !== requestId) return;
      if (!response.ok) throw new Error(data.error || 'Laden fehlgeschlagen.');
      if (!peopleResponse.ok) throw new Error(peopleData.error || 'Personen konnten nicht geladen werden.');
      const selectedPerson = person.value;
      const options = [new Option('Gesamter Klan', '')];
      for (const userId of peopleData.users || []) options.push(new Option(`Person ${userId}`, userId));
      person.replaceChildren(...options);
      if ([...person.options].some(option => option.value === selectedPerson)) person.value = selectedPerson;
      loaded = current;
      render(data);
      await loadDaily();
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
  person.addEventListener('change', loadDaily);
  dailyMetric.addEventListener('change', renderDaily);
  document.getElementById('wrappedRefresh').addEventListener('click', load);
  load();
})();
