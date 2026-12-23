async function fetchSetup(url) {
  let response;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 20000);
  try {
    response = await fetch(url, { signal: controller.signal });
  } catch (error) {
    if (error?.name === 'AbortError') {
      throw new Error('Das Laden hat zu lange gedauert. Prüfe die Verbindung und lade erneut.');
    }
    throw new Error('Prüfe deine Verbindung und lade die Seite erneut.');
  } finally {
    clearTimeout(timeout);
  }
  if (response.redirected && !response.headers.get('Content-Type')?.includes('application/json')) {
    throw new Error('Melde dich erneut im Dashboard an.');
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || 'Die Anfrage ist fehlgeschlagen (HTTP ' + response.status + ').');
  }
  return response;
}

async function startSetup(serverId, initialize) {
  if (!serverId) return;
  const notice = document.getElementById('setupNotice');
  try {
    await initialize();
    document.querySelector('.setup-body').inert = false;
    notice.hidden = true;
  } catch (error) {
    notice.querySelector('span').textContent = 'Einstellungen konnten nicht geladen werden. ' + error.message;
    notice.querySelector('button').hidden = false;
  }
}

async function submitSetup(button, action) {
  if (button.disabled) return;
  button.disabled = true;
  try {
    await action();
  } finally {
    button.disabled = false;
  }
}


function selectSetupValue(id, value) {
  if (!value) return;
  const select = document.getElementById(id);
  if (!Array.from(select.options).some(option => option.value === String(value))) {
    select.add(new Option('Bisherige Auswahl (' + value + ')', value));
  }
  select.value = value;
}
