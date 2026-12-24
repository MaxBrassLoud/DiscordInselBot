const servers = document.getElementById('serverSelect');
const groups = document.getElementById('featureGroups');
const notice = document.getElementById('directoryNotice');
const refresh = document.getElementById('refreshServers');
let revision = 0;
let availableServers = [];

async function selectServer() {
  const request = ++revision;
  const id = servers.value;
  const url = new URL(location.href);
  if (id) url.searchParams.set('server_id', id);
  else url.searchParams.delete('server_id');
  history.replaceState(null, '', url);
  groups.hidden = !id;
  notice.textContent = id ? '' : 'Wähle einen Server aus der Liste.';
  if (!id) return;
  const entries = groups.querySelectorAll('[data-feature]');
  const allowed = new Set(availableServers.find(server => String(server.server_id) === id)?.features || []);
  for (const entry of entries) {
    entry.hidden = !allowed.has(entry.dataset.feature);
    entry.search = new URLSearchParams({server_id: id});
    entry.querySelector('[data-status]').textContent = 'Status wird geladen …';
  }
  groups.querySelectorAll('section').forEach(section => {
    section.hidden = ![...section.querySelectorAll('[data-feature]')].some(entry => !entry.hidden);
  });
  let statuses = {};
  try {
    const response = await fetch('/api/setup/status/' + encodeURIComponent(id));
    if (response.ok) statuses = (await response.json()).statuses || {};
  } catch { /* The editors are available independently of their status. */ }
  if (request !== revision) return;
  for (const entry of entries) {
    const configured = statuses[entry.dataset.feature];
    entry.querySelector('[data-status]').textContent = configured === true ? 'Eingerichtet' :
      configured === false ? 'Noch offen' : 'Status unbekannt';
  }
}

async function loadServers(refreshRoles = false) {
  ++revision;
  groups.hidden = true;
  refresh.disabled = servers.disabled = true;
  notice.textContent = 'Server werden geladen …';
  try {
    if (refreshRoles) {
      const refreshed = await fetch('/api/setup/refresh-roles', {method: 'POST'});
      if (!refreshed.ok) throw new Error();
    }
    const response = await fetch('/api/setup/servers');
    if (!response.ok) throw new Error();
    const {servers: list} = await response.json();
    availableServers = list;
    servers.replaceChildren(new Option('Server auswählen …', ''));
    for (const server of list) servers.add(new Option(server.name, server.server_id));
    if (!list.length) {
      notice.textContent = 'Du benötigst Administratorrechte auf einem Server, auf dem der Bot Mitglied ist.';
      return;
    }
    servers.disabled = false;
    const requested = new URLSearchParams(location.search).get('server_id');
    servers.value = list.some(s => String(s.server_id) === requested) ? requested :
      list.length === 1 ? String(list[0].server_id) : '';
    selectServer();
  } catch {
    servers.replaceChildren(new Option('Serverliste nicht verfügbar', ''));
    notice.textContent = 'Die Server konnten nicht geladen werden. Versuche es mit „Aktualisieren“ erneut.';
  } finally {
    refresh.disabled = false;
  }
}
servers.addEventListener('change', selectServer);
refresh.addEventListener('click', () => loadServers(true));
loadServers();

