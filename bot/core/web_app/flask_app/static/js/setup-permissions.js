(() => {
  const panel = document.querySelector('.setup-permissions');
  if (!panel) return;
  const labels = {
    view_channel:'Kanäle ansehen', send_messages:'Nachrichten senden',
    embed_links:'Links einbetten', read_message_history:'Nachrichtenverlauf lesen',
    manage_messages:'Nachrichten verwalten', manage_roles:'Rollen verwalten',
    manage_channels:'Kanäle verwalten', moderate_members:'Mitglieder moderieren',
    kick_members:'Mitglieder kicken', ban_members:'Mitglieder bannen',
    add_reactions:'Reaktionen hinzufügen', attach_files:'Dateien anhängen',
    move_members:'Mitglieder verschieben', mute_members:'Mitglieder stummschalten',
    deafen_members:'Mitglieder taubschalten', manage_nicknames:'Nicknamen verwalten'
  };
  const common = ['view_channel','send_messages'];
  const extras = {
    applications:['embed_links','manage_roles','read_message_history'],
    cc_announcements:['embed_links'], cc_insel:[],
    editable_messages:['embed_links','manage_messages','read_message_history'],
    events:['embed_links'], geburtstage:['embed_links'],
    level:['embed_links','manage_roles'], linkprotection:['manage_messages'],
    media:['manage_messages','read_message_history'], moderation:['manage_messages','moderate_members','kick_members','ban_members'],
    rollen:['manage_roles'], spieleabend:['embed_links'], streamnotifications:['embed_links','manage_nicknames'],
    tickets:['embed_links','manage_channels','manage_roles','read_message_history'],
    webdashboard:[], welcomer:['embed_links','manage_roles'], wordfilter:['manage_messages'],
    voice:['manage_roles','manage_channels','move_members','mute_members','deafen_members','manage_nicknames','manage_messages','connect']
  };
  const roleLine = panel.querySelector('.setup-permissions-roles');
  const chips = panel.querySelector('.setup-permissions-chips');
  const retry = panel.querySelector('button');
  const accessLine = document.createElement('p');
  accessLine.className = 'setup-permissions-note';
  accessLine.setAttribute('role', 'status');
  panel.append(accessLine);
  let sequence = 0;
  async function check() {
    const current = ++sequence;
    const id = panel.dataset.serverId || document.getElementById('guildId')?.value.trim();
    chips.replaceChildren();
    retry.hidden = true;
    if (!/^\d+$/.test(id || '')) {
      roleLine.textContent = 'Wähle zuerst einen Server.';
      return;
    }
    const feature = panel.dataset.feature.replaceAll('_', '-');
    try {
      const access = await fetch('/api/setup/access/' + encodeURIComponent(id) + '/' + encodeURIComponent(feature));
      if (current !== sequence) return;
      accessLine.textContent = access.ok && !(await access.json()).can_edit
        ? 'Du hast für diese Einrichtung nur Leserechte.' : '';
    } catch { accessLine.textContent = ''; }
    roleLine.textContent = 'Bot-Rollen werden geprüft …';
    try {
      const response = await fetch('/api/setup/permissions/' + encodeURIComponent(id), {signal:AbortSignal.timeout(20000)});
      if (!response.ok || response.redirected) throw new Error();
      const data = await response.json();
      if (!data.permissions || !Array.isArray(data.bot_roles)) throw new Error();
      if (current !== sequence) return;
      roleLine.textContent = data.bot_roles.length
        ? 'Vorhandene Bot-Rollen: ' + data.bot_roles.map(role => role.name).join(', ')
        : 'Keine zusätzliche Bot-Rolle vorhanden. Die Rechte von @everyone gelten weiterhin.';
      const keys = [...new Set([...common, ...(extras[panel.dataset.feature] || [])])];
      for (const key of keys) {
        const chip = document.createElement('span');
        const known = typeof data.permissions[key] === 'boolean';
        const ok = data.permissions[key] === true;
        chip.className = 'setup-permissions-chip ' + (ok ? 'ok' : 'missing');
        chip.textContent = (ok ? '✓ ' : known ? '✗ ' : '? ') + labels[key] + (ok ? ' · vorhanden' : known ? ' · fehlt' : ' · unbekannt');
        chips.append(chip);
      }
    } catch {
      if (current !== sequence) return;
      roleLine.textContent = 'Bot-Rollen und Berechtigungen konnten nicht geprüft werden.';
      retry.hidden = false;
    }
  }
  retry.addEventListener('click', check);
  document.getElementById('loadMessages')?.addEventListener('click', check);
  document.getElementById('guildId')?.addEventListener('change', check);
  check();
})();
