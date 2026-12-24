(() => {
  const root = document.getElementById('rolePermissions');
  const endpoint = '/api/setup/role-permissions/' + encodeURIComponent(root.dataset.guild);
  const select = document.getElementById('roleSelect');
  const list = document.getElementById('roleList');
  const groups = document.getElementById('permissionGroups');
  const title = document.getElementById('roleTitle');
  const status = document.getElementById('roleStatus');
  const search = document.getElementById('permissionSearch');
  const save = document.getElementById('savePermissions');
  const reset = document.getElementById('resetPermissions');
  const reload = document.getElementById('reloadPermissions');
  const fullButton = document.getElementById('fullPermissions');
  const selectVisible = document.getElementById('selectVisiblePermissions');
  const clear = document.getElementById('clearPermissions');
  const tabs = [...root.querySelectorAll('[data-scope]')];
  const fullKey = 'bot.all';
  let roles = [], grants = {}, selected = '', scope = 'web', dirty = false, busy = false, full = false;

  const webDescriptions = {
    'web.tickets.view': 'Zeigt alle Tickets des Servers im Dashboard an.',
    'web.tickets.manage': 'Erlaubt das Bearbeiten und Schließen aller Tickets im Dashboard.',
    'web.applications.view': 'Zeigt alle Bewerbungen des Servers im Dashboard an.',
    'web.applications.manage': 'Erlaubt Entscheidungen und Änderungen an Bewerbungen im Dashboard.',
    'web.moderation.view': 'Zeigt Moderationsprotokolle und Personenakten im Dashboard an.',
    'web.moderation.notes': 'Erlaubt das Lesen von Moderationsprotokollen und das Hinzufügen von Notizen.'
  };
  function describe(key, label) {
    if (webDescriptions[key]) return webDescriptions[key];
    if (key === 'discord.time.set') return 'Erlaubt das Ändern der Server-Zeitzone über /time.';
    if (key === 'discord.context.warn' || key === 'discord.ticket.manage' ||
        key === 'discord.bewerbung.review' || key.startsWith('discord.voice.panel.')) {
      return 'Erlaubt diese Aktion in den Discord-Schaltflächen oder im Kontextmenü.';
    }
    if (key === 'discord.linkprotection.approve') {
      return 'Erlaubt das Freigeben oder Ablehnen von Link-Anfragen über die Moderationsschaltflächen.';
    }
    if (key.startsWith('web.setup.')) {
      const feature = label.split(' · ')[0];
      return key.endsWith('.edit')
        ? 'Erlaubt das Ändern der Einrichtung „' + feature + '“ im Dashboard. Leserechte sind enthalten.'
        : 'Zeigt die Einrichtung „' + feature + '“ im Dashboard an.';
    }
    if (key.startsWith('discord.')) {
      const command = key.slice(8).split('.').join(' ');
      return 'Erlaubt diese Aktion über /' + command + ' auf diesem Server.';
    }
    return '';
  }
  const controls = () => [...groups.querySelectorAll('.permission-choice')];
  const checked = () => {
    const keys = full ? [fullKey] : [];
    for (const control of controls()) {
      if (control.value === 'deny') keys.push('deny:' + control.dataset.key);
      if (!full && control.value === 'allow') keys.push(control.dataset.key);
    }
    return keys.sort();
  };
  function updateGroups() {
    groups.querySelectorAll('.permission-group').forEach(group => {
      const inputs = [...group.querySelectorAll('.permission-choice')];
      const count = inputs.filter(input => input.value !== 'default').length;
      group.querySelector('.group-count').textContent = count + ' / ' + inputs.length;
      group.querySelector('.group-select').disabled = inputs.every(input => input.value === 'allow');
      group.querySelector('.group-clear').disabled = count === 0;
      group.querySelector('.group-deny').disabled = inputs.every(input => input.value === 'deny');
    });
    fullButton.setAttribute('aria-pressed', String(full));
  }
  function setInputs(inputs, value) {
    if (busy) return;
    if (value === 'default') full = false;
    inputs.forEach(input => { input.value = value; });
    update();
  }
  function message(text, state = '') {
    status.textContent = text;
    status.dataset.state = state;
  }
  function update() {
    updateGroups();
    dirty = JSON.stringify(checked()) !== JSON.stringify([...(grants[selected] || [])].sort());
    save.disabled = reset.disabled = busy || !selected || !dirty;
    fullButton.disabled = selectVisible.disabled = clear.disabled = busy || !selected;
    message(dirty ? 'Ungespeicherte Änderungen' : 'Alle Änderungen gespeichert', dirty ? 'dirty' : '');
  }
  function renderSelection() {
    const active = new Set(grants[selected] || []);
    full = active.has(fullKey);
    controls().forEach(el => {
      const key = el.dataset.key;
      el.value = active.has('deny:' + key) ? 'deny' : (full || active.has(key) ? 'allow' : 'default');
    });
    const role = roles.find(item => item.id === selected);
    title.textContent = role ? 'Rolle bearbeiten – ' + role.name : 'Rolle bearbeiten';
    select.value = selected;
    list.querySelectorAll('button').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.role === selected));
    });
    update();
  }
  function choose(id) {
    if (busy || id === selected) { select.value = selected; return; }
    if (dirty && !confirm('Ungespeicherte Änderungen verwerfen?')) { select.value = selected; return; }
    selected = id;
    renderSelection();
    root.querySelector('.role-content').scrollTop = 0;
  }
  function renderRoles() {
    list.replaceChildren();
    select.replaceChildren();
    for (const role of roles) {
      select.add(new Option(role.name, role.id));
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'role-choice';
      button.dataset.role = role.id;
      const dot = document.createElement('span');
      dot.className = 'role-dot';
      dot.setAttribute('aria-hidden', 'true');
      if (Number.isInteger(role.color) && role.color > 0 && role.color <= 0xffffff) {
        dot.style.setProperty('--role-color', '#' + role.color.toString(16).padStart(6, '0'));
      }
      const name = document.createElement('span');
      name.className = 'role-choice-name';
      name.textContent = role.name;
      button.append(dot, name);
      button.addEventListener('click', () => choose(role.id));
      list.append(button);
    }
    if (!roles.some(role => role.id === selected)) selected = roles[0]?.id || '';
  }
  function renderGroups(catalog) {
    groups.replaceChildren();
    for (const [heading, permissions] of Object.entries(catalog)) {
      const group = document.createElement('details');
      group.className = 'permission-group';
      group.dataset.scope = heading.startsWith('Web') ? 'web' : 'discord';
      group.open = group.dataset.scope === 'web';
      const summary = document.createElement('summary');
      const summaryName = document.createElement('span');
      summaryName.textContent = heading;
      const count = document.createElement('span');
      count.className = 'group-count';
      summary.append(summaryName, count);
      const items = document.createElement('div');
      items.className = 'permission-items';
      const toolbar = document.createElement('div');
      toolbar.className = 'group-tools';
      for (const [label, className, value] of [
        ['Kategorie erlauben', 'group-select', 'allow'], ['Kategorie verweigern', 'group-deny', 'deny'],
        ['Kategorie auf Standard', 'group-clear', 'default']
      ]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = className;
        button.textContent = label;
        button.addEventListener('click', () => setInputs([...items.querySelectorAll('.permission-choice')], value));
        toolbar.append(button);
      }
      items.append(toolbar);
      for (const [key, label] of Object.entries(permissions)) {
        const row = document.createElement('label');
        row.className = 'permission-row';
        const copy = document.createElement('span');
        copy.className = 'permission-copy';
        const name = document.createElement('strong');
        name.textContent = label;
        const desc = document.createElement('small');
        desc.textContent = describe(key, label);
        const input = document.createElement('select');
        input.className = 'permission-choice';
        input.setAttribute('aria-label', label);
        input.dataset.key = key;
        for (const [value, text] of [['default', 'Standard'], ['allow', 'Erlauben'], ['deny', 'Verweigern']]) {
          input.add(new Option(text, value));
        }
        copy.append(name, desc);
        row.append(copy, input);
        items.append(row);
      }
      group.append(summary, items);
      groups.append(group);
    }
    filter();
  }
  function filter() {
    const query = search.value.toLocaleLowerCase().trim();
    let visible = 0;
    groups.querySelectorAll('.permission-group').forEach(group => {
      const inScope = scope === 'all' || group.dataset.scope === scope;
      let matches = 0;
      group.querySelectorAll('.permission-row').forEach(row => {
        const match = !query || (row.textContent + ' ' + row.querySelector('.permission-choice').dataset.key + ' ' +
          group.querySelector('summary').textContent).toLocaleLowerCase().includes(query);
        row.hidden = !match;
        if (match) matches++;
      });
      group.hidden = !inScope || !matches;
      if (!group.hidden) {
        visible += matches;
        if (query) group.open = true;
      }
    });
    document.getElementById('emptyPermissions').hidden = visible > 0;
    tabs.forEach(tab => tab.setAttribute('aria-pressed', String(tab.dataset.scope === scope)));
  }
  async function load() {
    busy = true;
    select.disabled = save.disabled = reset.disabled = reload.disabled = true;
    groups.inert = list.inert = true;
    message('Berechtigungen werden geladen …');
    try {
      const response = await fetch(endpoint);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Laden fehlgeschlagen');
      roles = data.roles;
      grants = data.grants;
      renderRoles();
      renderGroups(data.catalog);
      renderSelection();
    } catch (error) {
      message(error.message || 'Laden fehlgeschlagen', 'error');
    } finally {
      busy = false;
      groups.inert = list.inert = false;
      select.disabled = !roles.length;
      reload.disabled = false;
      save.disabled = reset.disabled = !selected || !dirty;
    }
  }
  select.addEventListener('change', () => choose(select.value));
  groups.addEventListener('change', event => {
    if (event.target.value === 'default') full = false;
    update();
  });
  fullButton.addEventListener('click', () => {
    if (busy || !selected) return;
    if (selected === root.dataset.guild && !confirm('Vollzugriff für @everyone gilt für alle Mitglieder. Fortfahren?')) return;
    full = true;
    controls().forEach(input => { input.value = 'allow'; });
    update();
  });
  selectVisible.addEventListener('click', () => {
    const inputs = [...groups.querySelectorAll('.permission-group:not([hidden]) .permission-row:not([hidden]) .permission-choice')];
    setInputs(inputs, 'allow');
  });
  clear.addEventListener('click', () => setInputs(controls(), 'default'));
  search.addEventListener('input', filter);
  tabs.forEach(tab => tab.addEventListener('click', () => {
    scope = tab.dataset.scope;
    filter();
    if (scope === 'discord' && !search.value) {
      const first = [...groups.querySelectorAll('.permission-group')].find(group => !group.hidden);
      if (first) first.open = true;
    }
  }));
  reset.addEventListener('click', renderSelection);
  reload.addEventListener('click', () => { if (!dirty || confirm('Ungespeicherte Änderungen verwerfen?')) load(); });
  save.addEventListener('click', async () => {
    const permissions = checked();
    if (selected === root.dataset.guild && permissions.includes(fullKey) &&
        !confirm('Wirklich allen Mitgliedern sämtliche Bot-Rechte geben?')) return;
    busy = true;
    select.disabled = save.disabled = reset.disabled = reload.disabled = true;
    groups.inert = list.inert = true;
    message('Wird gespeichert …');
    try {
      const response = await fetch(endpoint, {method: 'PUT', headers: {
        'Content-Type': 'application/json', 'X-Role-CSRF': root.dataset.csrf
      }, body: JSON.stringify({role_id: selected, permissions})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Speichern fehlgeschlagen');
      grants[selected] = permissions;
      update();
      message('Rollenrechte gespeichert.');
    } catch (error) {
      message(error.message || 'Speichern fehlgeschlagen', 'error');
    } finally {
      busy = false;
      groups.inert = list.inert = false;
      select.disabled = !roles.length;
      reload.disabled = false;
      save.disabled = reset.disabled = !dirty;
    }
  });
  window.addEventListener('beforeunload', event => { if (dirty) { event.preventDefault(); event.returnValue = ''; } });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.defaultPrevented && document.activeElement !== search) {
      root.querySelector('.role-back').click();
    }
  });
  load();
})();
