(() => {
  const $ = id => document.getElementById(id);
  const form = $('messageForm');
  const submit = form.querySelector('[type=submit]');
  const labels = {text: 'Freitext', coordinates: 'Minecraft-Koordinaten', progress: 'Fortschrittsbalken', checklist: 'Material- / Aufgabenliste'};
  let loadedGuild = '', busy = false;
  const notice = message => { $('messageNotice').textContent = message; };
  function updateFormat() {
    const text = $('messageFormat').value === 'text';
    $('colorField').hidden = text;
    $('formatHint').textContent = text
      ? 'Normaler Discord-Text. Titel und Modulnamen werden fett dargestellt. Maximal 2.000 Zeichen insgesamt.'
      : 'Embed mit Farbe und formatierten Modulen. Maximal 6.000 Zeichen insgesamt.';
  }
  $('messageFormat').addEventListener('change', updateFormat);
  updateFormat();

  function readModules() {
    return [...$('moduleList').children].map(card => {
      const segment = {type: card.dataset.type};
      card.querySelectorAll('[data-key]').forEach(input => {
        segment[input.dataset.key] = input.type === 'checkbox' ? input.checked : input.value;
      });
      return segment;
    });
  }

  function renderModules(segments) {
    $('moduleList').replaceChildren();
    segments.forEach((segment, index) => {
      const kind = segment.type || 'text';
      const card = document.createElement('section');
      card.className = 'message-module';
      card.dataset.type = kind;
      const actions = document.createElement('div');
      actions.className = 'module-actions';
      const title = document.createElement('strong');
      title.textContent = `${index + 1}. ${labels[kind] || kind}`;
      actions.append(title);
      for (const [label, delta] of [['Nach oben', -1], ['Nach unten', 1], ['Entfernen', 0]]) {
        const button = document.createElement('button');
        button.type = 'button'; button.className = 'button button-secondary'; button.textContent = label;
        button.setAttribute('aria-label', `${label}: Modul ${index + 1}`);
        button.disabled = delta === -1 && index === 0 || delta === 1 && index === segments.length - 1;
        button.addEventListener('click', () => {
          if (busy) return;
          const current = readModules();
          if (!delta) current.splice(index, 1);
          else [current[index], current[index + delta]] = [current[index + delta], current[index]];
          renderModules(current);
        });
        actions.append(button);
      }
      card.append(actions);
      function field(key, label, max, multiline = false, required = true, fallback = '') {
        const wrapper = document.createElement('div'); wrapper.className = 'field';
        const caption = document.createElement('label'); caption.textContent = label;
        const input = document.createElement(multiline ? 'textarea' : 'input');
        input.id = `module-${index}-${key}`; caption.htmlFor = input.id;
        input.dataset.key = key; input.maxLength = max; input.required = required;
        input.value = segment[key] ?? fallback;
        if (key === 'current' || key === 'target') { input.inputMode = 'numeric'; input.pattern = '[0-9]{1,16}'; }
        wrapper.append(caption, input); card.append(wrapper);
      }
      field('name', 'Überschrift', 256);
      if (kind === 'coordinates') {
        for (const key of ['x', 'y', 'z']) field(key, key.toUpperCase(), 24);
        field('dimension', 'Dimension', 64, false, true, 'Overworld');
      } else if (kind === 'progress') {
        field('current', 'Aktueller Fortschritt', 16);
        field('target', 'Zielwert (größer als 0)', 16);
        field('unit', 'Einheit (optional)', 32, false, false, 'Items');
      } else if (kind === 'checklist') {
        field('items_text', 'Materialien / Aufgaben – eine Zeile pro Eintrag', 1024, true, true, segment.value || '');
      } else {
        field('value', 'Inhalt', 1024, true);
      }
      const inline = document.createElement('label'); inline.className = 'module-inline';
      const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.dataset.key = 'inline'; checkbox.checked = Boolean(segment.inline);
      inline.append(checkbox, document.createTextNode('Neben anderen Modulen anzeigen')); card.append(inline);
      $('moduleList').append(card);
    });
    $('moduleCount').textContent = `${segments.length} / 25`;
    $('addModule').disabled = busy || segments.length >= 25;
  }

  function resetEditor() {
    form.reset(); $('recordId').value = ''; renderModules([]); updateFormat();
    submit.textContent = 'Nachricht senden'; $('cancelEdit').hidden = true;
  }
  function editMessage(message) {
    if (busy) return;
    const data = message.embed_data || {};
    $('messageFormat').value = data.format || 'embed'; updateFormat();
    $('recordId').value = message.id;
    if (![...$('channelId').options].some(o => o.value === String(message.channel_id))) {
      $('channelId').add(new Option(`Bisheriger Kanal (${message.channel_id})`, message.channel_id));
    }
    $('channelId').value = message.channel_id;
    $('embedTitle').value = data.title || ''; $('embedDescription').value = data.description || '';
    $('embedColor').value = '#' + Number(data.color ?? 0x3498db).toString(16).padStart(6, '0');
    renderModules(data.segments || []);
    submit.textContent = 'Änderungen speichern'; $('cancelEdit').hidden = false;
    notice(`Nachricht ${message.id} bearbeiten`);
    $('embedTitle').focus();
  }
  async function jsonResponse(response) {
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || 'Die Anfrage ist fehlgeschlagen.');
    return data;
  }
  async function loadMessages(guild) {
    if (!/^\d{5,25}$/.test(guild)) throw new Error('Bitte eine gültige Server-ID eingeben.');
    const data = await jsonResponse(await fetch(`/api/setup/editable-messages/${encodeURIComponent(guild)}`));
    loadedGuild = guild;
    $('channelId').replaceChildren(new Option('Kanal auswählen …', ''));
    data.channels.forEach(channel => $('channelId').add(new Option(`#${channel.name}`, channel.id)));
    $('messageList').replaceChildren();
    data.messages.forEach(message => {
      const row = document.createElement('div'); row.className = 'saved-message';
      const info = document.createElement('span'), title = document.createElement('strong'), detail = document.createElement('small');
      title.textContent = message.embed_data?.title || 'Ohne Titel';
      detail.textContent = `ID ${message.id} · ${message.embed_data?.format === 'text' ? 'Text' : 'Embed'} · ${(message.embed_data?.segments || []).length} Module`;
      info.append(title, detail);
      const edit = document.createElement('button'); edit.type = 'button'; edit.className = 'button button-secondary'; edit.textContent = 'Bearbeiten';
      edit.addEventListener('click', () => editMessage(message)); row.append(info, edit); $('messageList').append(row);
    });
    if (!data.messages.length) $('messageList').textContent = 'Noch keine Nachrichten gespeichert.';
  }
  function setBusy(value) {
    busy = value; submit.disabled = value; $('loadMessages').disabled = value;
    $('guildId').disabled = value; $('cancelEdit').disabled = value;
    form.inert = value;
    $('addModule').disabled = value || readModules().length >= 25;
  }
  async function selectGuild() {
    if (busy) return;
    setBusy(true); loadedGuild = ''; resetEditor(); notice('Lade Server und Nachrichten …');
    try { await loadMessages($('guildId').value.trim()); notice(''); }
    catch (error) { notice(error.message); $('messageList').replaceChildren(); }
    finally { setBusy(false); }
  }
  $('loadMessages').addEventListener('click', selectGuild);
  $('cancelEdit').addEventListener('click', () => { if (!busy) { resetEditor(); notice(''); } });
  $('addModule').addEventListener('click', () => {
    if (busy) return;
    const segments = readModules(); if (segments.length >= 25) return;
    segments.push({type: $('moduleType').value}); renderModules(segments);
    $('moduleList').lastElementChild.querySelector('[data-key=name]').focus();
  });
  form.addEventListener('submit', async event => {
    event.preventDefault(); if (busy) return;
    if (!loadedGuild || loadedGuild !== $('guildId').value.trim()) { notice('Bitte den ausgewählten Server zuerst laden.'); return; }
    const payload = {id: $('recordId').value || null, channel_id: $('channelId').value,
      format: $('messageFormat').value,
      title: $('embedTitle').value, description: $('embedDescription').value,
      color: parseInt($('embedColor').value.slice(1), 16), segments: readModules()};
    setBusy(true); notice('Speichere Nachricht …');
    try {
      const data = await jsonResponse(await fetch(`/api/setup/editable-messages/${encodeURIComponent(loadedGuild)}`, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)
      }));
      resetEditor();
      try { await loadMessages(loadedGuild); notice(`Nachricht ${data.id} wurde in Discord gespeichert.`); }
      catch (_) { notice(`Nachricht ${data.id} wurde gespeichert. Die Liste konnte nicht aktualisiert werden.`); }
    } catch (error) { notice(error.message); }
    finally { setBusy(false); }
  });
  if ($('guildId').value) selectGuild();
})();
