(() => {
  const sidebar = document.getElementById('sidebar');
  const overlay = document.getElementById('sidebarOverlay');
  const menu = document.querySelector('[data-ticket-menu]');
  if (!sidebar || !overlay || !menu) return;
  const setOpen = open => {
    sidebar.classList.toggle('open', open);
    overlay.classList.toggle('active', open);
    menu.setAttribute('aria-expanded', String(open));
    menu.setAttribute('aria-label', open ? 'Navigation schließen' : 'Navigation öffnen');
  };
  menu.addEventListener('click', () => setOpen(!sidebar.classList.contains('open')));
  overlay.addEventListener('click', () => setOpen(false));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && sidebar.classList.contains('open')) {
      setOpen(false);
      menu.focus();
    }
  });
  const viewport = window.matchMedia('(min-width: 769px)');
  viewport.addEventListener('change', () => setOpen(false));

  const list = document.getElementById('serverList');
  const selection = new URLSearchParams(location.search).get('server_id');
  function destination(id) {
    const url = new URL(location.href);
    // Detail IDs belong to one server; switch to its list before changing server.
    url.pathname = url.pathname.replace(/^(\/dashboard\/(?:tickets|applications))\/\d+$/, '$1');
    url.searchParams.set('server_id', id);
    return url.pathname + url.search;
  }
  function notice(message) {
    const text = document.createElement('span');
    text.className = 'sidebar-server-status';
    text.textContent = message;
    list.replaceChildren(text);
  }
  fetch('/api/guild').then(async response => {
    if (!response.ok) throw new Error('Serverliste nicht verfügbar');
    const data = await response.json();
    const servers = data.servers || [];
    if (!servers.length) { notice('Keine Server'); return; }
    list.replaceChildren(...servers.map(server => {
      const link = document.createElement('a');
      const id = String(server.server_id);
      const name = String(server.guild_name || id);
      link.className = 'server-item' + (id === selection ? ' active' : '');
      link.href = destination(id);
      link.title = name;
      const icon = document.createElement(server.guild_icon ? 'img' : 'div');
      if (server.guild_icon) {
        icon.className = 'server-icon';
        icon.src = server.guild_icon;
        icon.alt = '';
        icon.addEventListener('error', () => { icon.src = '/static/assets/server-placeholder.svg'; }, {once: true});
      } else {
        icon.className = 'server-icon-ph';
        icon.textContent = name.slice(0, 2).toUpperCase();
      }
      const label = document.createElement('span');
      label.className = 'server-name';
      label.textContent = name;
      link.append(icon, label);
      return link;
    }));
  }).catch(() => notice('Server konnten nicht geladen werden'));
})();
