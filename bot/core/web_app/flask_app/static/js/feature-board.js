/* Feature board. Card data stays local; histories are fetched when opened. */
(() => {
  'use strict';

  const statuses = {
    proposed: { label: 'Vorgeschlagen', tone: 'var(--fb-violet)' },
    accepted: { label: 'Angenommen', tone: 'var(--fb-blue)' },
    in_progress: { label: 'In Bearbeitung', tone: 'var(--fb-amber)' },
    done: { label: 'Erledigt', tone: 'var(--fb-green-ink)' },
    rejected: { label: 'Abgelehnt', tone: 'var(--fb-neutral)' }
  };
  const priorities = {
    important: { label: 'Wichtig', tone: 'var(--fb-red)' },
    normal: { label: 'Normal', tone: 'var(--fb-blue)' },
    can_wait: { label: 'Kann warten', tone: 'var(--fb-neutral)' },
    bug: { label: 'Bug', tone: 'var(--fb-amber)' }
  };
  const icons = {
    layers: '<path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5"/>',
    activity: '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    check: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    flag: '<path d="M5 21V4m0 1c5-4 9 4 15 0v10c-6 4-10-4-15 0"/>'
  };
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[c]);
  const icon = name => `<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
  const date = value => {
    const parsed = new Date(value);
    return value && !Number.isNaN(parsed.getTime()) ? parsed.toLocaleString('de-DE') : 'Unbekannt';
  };
  const validId = id => Number.isSafeInteger(Number(id)) && Number(id) > 0;
  const histories = new Map();
  const pending = new Set();
  let items = [];
  let view = 'board';
  let loaded = false;
  let loading = false;
  let creating = false;
  let activeId = null;
  let dialogVersion = 0;
  let draggedId = null;
  let toastTimer;
  let searchTimer;

  try {
    if (localStorage.getItem('insel-feature-view') === 'list') view = 'list';
  } catch (_) {}

  async function request(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers }
    });
    let data;
    try { data = await response.json(); } catch (_) { data = {}; }
    if (!response.ok) throw new Error(data.error || `Anfrage fehlgeschlagen (${response.status}).`);
    return data;
  }
  function toast(message) {
    const el = $('boardToast');
    el.textContent = message;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 3500);
  }
  function options(values, selected = '') {
    return Object.entries(values).map(([key, value]) =>
      `<option value="${key}" ${key === selected ? 'selected' : ''}>${value.label}</option>`
    ).join('');
  }
  function normalize(item) {
    return { ...item, id: Number(item.id), searchText: [
      item.id, item.title, item.description, item.creator_name
    ].join(' ').toLocaleLowerCase('de-DE') };
  }
  function renderStats() {
    const stats = [
      ['Gesamt', items.length, 'layers', 'var(--fb-green-ink)'],
      ['In Bearbeitung', items.filter(x => x.status === 'in_progress').length, 'activity', 'var(--fb-amber)'],
      ['Erledigt', items.filter(x => x.status === 'done').length, 'check', 'var(--fb-green-ink)'],
      ['Wichtig oder Bug', items.filter(x => x.priority === 'important' || x.priority === 'bug').length, 'flag', 'var(--fb-red)']
    ];
    $('boardStats').innerHTML = stats.map(([label, count, symbol, tone]) =>
      `<div class="fb-stat"><span class="fb-stat-icon" style="--tone:${tone}">${icon(symbol)}</span>
        <div><span class="fb-stat-value">${count}</span><span class="fb-stat-label">${label}</span></div></div>`
    ).join('');
  }
  function badge(label, tone) {
    return `<span class="fb-badge" style="--tone:${tone}">${esc(label)}</span>`;
  }
  function card(item, list = false) {
    const priority = priorities[item.priority] || { label: 'Unbekannt', tone: 'var(--fb-neutral)' };
    const status = statuses[item.status] || { label: 'Unbekannt', tone: 'var(--fb-neutral)' };
    const canDrag = !list && !pending.has(item.id);
    return `<article class="fb-card" data-id="${item.id}" ${canDrag ? 'draggable="true"' : ''}>
      <button class="fb-card-open" data-open="${item.id}" aria-label="Feature #${item.id}: ${esc(item.title)} öffnen">
        <span class="fb-card-id">#${item.id}</span>
        <span class="fb-card-title">${esc(item.title)}</span>
        <span class="fb-card-desc">${esc(item.description)}</span>
      </button>
      ${list ? badge(status.label, status.tone) : ''}
      <div class="fb-card-meta">${badge(priority.label, priority.tone)}
        ${item.is_mbl_created ? badge('MBL', 'var(--fb-violet)') : ''}
        <span class="fb-author">${esc(item.creator_name || 'Unbekannt')}</span>
      </div>
    </article>`;
  }
  function filteredItems() {
    const query = $('boardSearch').value.trim().toLocaleLowerCase('de-DE');
    const status = $('statusFilter').value;
    const priority = $('priorityFilter').value;
    const sort = $('sortOrder').value;
    const result = items.filter(x => (!query || x.searchText.includes(query))
      && (!status || x.status === status) && (!priority || x.priority === priority));
    const rank = { important: 0, bug: 1, normal: 2, can_wait: 3 };
    result.sort((a, b) => {
      if (sort === 'priority') {
        const difference = (rank[a.priority] ?? 9) - (rank[b.priority] ?? 9);
        if (difference) return difference;
      }
      const difference = (Date.parse(a.created_at) || 0) - (Date.parse(b.created_at) || 0);
      return (sort === 'oldest' ? difference : -difference) || b.id - a.id;
    });
    return result;
  }
  // Reuse cards across filters and moves so focus and scroll position survive
  // updates. Only changed card content is rebuilt.
  function reconcileCards(parent, entries, list, pool) {
    let cursor = parent.firstElementChild;
    for (const item of entries) {
      const signature = JSON.stringify([item.title, item.description, item.priority,
        item.creator_name, item.is_mbl_created, list ? item.status : null, pending.has(item.id)]);
      let node = pool.get(item.id);
      if (!node || node.cardSignature !== signature) {
        const template = document.createElement('template');
        template.innerHTML = card(item, list).trim();
        const replacement = template.content.firstElementChild;
        replacement.cardSignature = signature;
        if (node?.parentElement === parent) {
          if (cursor === node) cursor = node.nextElementSibling;
          node.remove();
        }
        node = replacement;
      }
      if (node !== cursor) parent.insertBefore(node, cursor);
      cursor = node.nextElementSibling;
    }
    while (cursor) {
      const next = cursor.nextElementSibling;
      cursor.remove();
      cursor = next;
    }
    if (!entries.length) {
      const empty = document.createElement('div');
      empty.className = 'fb-empty';
      empty.textContent = list ? 'Keine passenden Features.' : 'Keine Features';
      parent.appendChild(empty);
    }
  }
  function cardPool(container) {
    const pool = new Map();
    container.querySelectorAll('.fb-card').forEach(node => pool.set(Number(node.dataset.id), node));
    container.querySelectorAll('.fb-empty').forEach(node => node.remove());
    return pool;
  }
  function render() {
    const filtered = filteredItems();
    const isBoard = view === 'board';
    const hasFilters = Boolean($('boardSearch').value.trim() || $('statusFilter').value || $('priorityFilter').value);
    $('boardView').setAttribute('aria-pressed', String(isBoard));
    $('listView').setAttribute('aria-pressed', String(!isBoard));
    $('kanban').hidden = !isBoard || !loaded;
    $('columnNav').hidden = !isBoard || !loaded;
    $('featureList').hidden = isBoard || !loaded;
    $('resetFilters').hidden = !hasFilters;
    $('resultCount').textContent = loaded ? `${filtered.length} von ${items.length} Features` : '';
    document.querySelector('.fb-hint').hidden = !isBoard || !loaded;
    if (!loaded) return;
    if (isBoard) {
      const groups = Object.fromEntries(Object.keys(statuses).map(key => [key, []]));
      filtered.forEach(item => { if (groups[item.status]) groups[item.status].push(item); });
      const board = $('kanban');
      if (!board.children.length) {
        board.innerHTML = Object.entries(statuses).map(([key, status]) =>
          `<section class="fb-column" data-status="${key}" style="--tone:${status.tone}" aria-label="${status.label}">
            <div class="fb-column-head"><span class="fb-status-dot"></span><h2>${status.label}</h2><span class="fb-count"></span></div>
            <div class="fb-column-body"></div>
          </section>`
        ).join('');
      }
      const pool = cardPool(board);
      board.querySelectorAll('.fb-column').forEach(column => {
        const entries = groups[column.dataset.status];
        column.querySelector('.fb-count').textContent = entries.length;
        reconcileCards(column.querySelector('.fb-column-body'), entries, false, pool);
      });
      $('featureList').replaceChildren();
    } else {
      const list = $('featureList');
      reconcileCards(list, filtered, true, cardPool(list));
      $('kanban').replaceChildren();
    }
  }
  async function load() {
    if (loading || creating || pending.size) return;
    loading = true;
    $('refreshBoard').disabled = true;
    if (!loaded) $('boardMessage').hidden = false;
    $('boardMessage').textContent = 'Features werden geladen …';
    try {
      const data = await request('/api/features?summary=1');
      items = (data.suggestions || []).filter(x => validId(x.id)).map(normalize);
      histories.clear();
      loaded = true;
      $('boardMessage').hidden = true;
      renderStats();
      render();
    } catch (error) {
      if (loaded) {
        $('boardMessage').hidden = true;
        toast(error.message || 'Aktualisierung fehlgeschlagen.');
      } else {
        $('boardMessage').textContent = `Laden fehlgeschlagen. ${error.message || ''} Bitte „Aktualisieren“ wählen.`;
      }
    } finally {
      loading = false;
      $('refreshBoard').disabled = false;
    }
  }
  function setView(next) {
    view = next;
    try { localStorage.setItem('insel-feature-view', next); } catch (_) {}
    render();
  }
  function showDialog(html, id = null) {
    activeId = id;
    dialogVersion++;
    $('dialogContent').innerHTML = html;
    if (!$('featureDialog').open) $('featureDialog').showModal();
  }
  const closeButton = '<button type="button" class="fb-close" data-close aria-label="Dialog schließen">✕</button>';
  function closeDialog() { $('featureDialog').close(); }
  $('featureDialog').addEventListener('close', () => { activeId = null; dialogVersion++; });
  $('featureDialog').addEventListener('click', event => {
    if (event.target === $('featureDialog') || event.target.closest('[data-close]')) closeDialog();
  });
  function formError(message) {
    const el = $('formError');
    if (el) el.textContent = message;
  }
  function openNew() {
    showDialog(`<div class="fb-dialog-head"><h2 id="dialogTitle">Neues Feature</h2>${closeButton}</div>
      <p class="fb-dialog-sub">Neue Features werden als „Angenommen“ angelegt.</p>
      <form id="newForm">
        <div class="fb-field"><label for="newTitle">Titel</label><input id="newTitle" required maxlength="200" autofocus></div>
        <div class="fb-field"><label for="newDesc">Beschreibung</label><textarea id="newDesc" required maxlength="5000"></textarea></div>
        <div class="fb-field"><label for="newPriority">Priorität</label><select id="newPriority">${options(priorities, 'normal')}</select></div>
        <p id="formError" class="fb-form-error" role="alert"></p>
        <div class="fb-actions"><button class="fb-btn fb-primary" type="submit">Anlegen</button><button class="fb-btn" type="button" data-close>Abbrechen</button></div>
      </form>`);
    $('newForm').addEventListener('submit', async event => {
      event.preventDefault();
      const title = $('newTitle').value.trim(), description = $('newDesc').value.trim();
      if (!title || !description) { formError('Titel und Beschreibung sind erforderlich.'); return; }
      if (loading || creating) { formError('Bitte warten, bis die laufende Anfrage abgeschlossen ist.'); return; }
      const button = event.currentTarget.querySelector('[type="submit"]');
      const version = dialogVersion;
      creating = true;
      button.disabled = true;
      try {
        const data = await request('/api/features', { method: 'POST', body: JSON.stringify({
          title, description, priority: $('newPriority').value
        }) });
        if (data.suggestion && validId(data.suggestion.id)) {
          items = [normalize(data.suggestion), ...items.filter(x => x.id !== Number(data.suggestion.id))];
          loaded = true;
          $('boardMessage').hidden = true;
          renderStats(); render();
        } else { toast('Feature angelegt. Bitte das Board aktualisieren.'); }
        if (version === dialogVersion) closeDialog();
        toast('Feature angelegt.');
      } catch (error) { if (version === dialogVersion) formError(error.message); else toast(error.message); }
      finally { creating = false; button.disabled = false; }
    });
  }
  function renderHistory(comments) {
    return comments.map(c => {
      const transition = c.from_status && statuses[c.from_status] && statuses[c.to_status]
        ? `<p class="fb-dialog-sub">${statuses[c.from_status].label} → ${statuses[c.to_status].label}</p>` : '';
      return `<div class="fb-history-entry"><div class="fb-history-head">
        <span>${esc(c.author_name || 'Unbekannt')}${c.author_is_mbl ? ' · MBL' : ''}</span>
        <span class="fb-history-date">${date(c.created_at)}</span></div>
        ${transition}<p>${esc(c.content)}</p></div>`;
    }).join('') || '<p class="fb-dialog-sub">Noch keine Kommentare.</p>';
  }
  function openDetail(id) {
    const item = items.find(x => x.id === id);
    if (!item || pending.has(id)) return;
    showDialog(`<div class="fb-dialog-head"><h2 id="dialogTitle">#${id} · ${esc(item.title)}</h2>${closeButton}</div>
      <p class="fb-dialog-sub">Von ${esc(item.creator_name || 'Unbekannt')} · ${date(item.created_at)}</p>
      <div class="fb-field"><label>Beschreibung</label><div class="fb-description">${esc(item.description)}</div></div>
      <form id="detailForm">
        <div class="fb-fields-row">
          <div class="fb-field"><label for="detailStatus">Status</label><select id="detailStatus">${options(statuses, item.status)}</select></div>
          <div class="fb-field"><label for="detailPriority">Priorität</label><select id="detailPriority">${options(priorities, item.priority)}</select></div>
        </div>
        <div class="fb-field"><label for="detailComment">Kommentar (optional)</label><textarea id="detailComment" maxlength="5000" placeholder="Notiz zum Statuswechsel …"></textarea></div>
        <p id="formError" class="fb-form-error" role="alert"></p>
        <div class="fb-actions"><button class="fb-btn fb-primary" type="submit">Speichern</button><button class="fb-btn" type="button" data-close>Schließen</button></div>
      </form>
      <h3>Verlauf</h3><div id="detailHistory" class="fb-history"><p class="fb-dialog-sub">Verlauf wird geladen …</p></div>`, id);
    const version = dialogVersion;
    if (histories.has(id)) $('detailHistory').innerHTML = renderHistory(histories.get(id));
    else request(`/api/features/${id}`).then(data => {
      const comments = data.suggestion?.comments || [];
      if (dialogVersion === version) {
        histories.set(id, comments);
        $('detailHistory').innerHTML = renderHistory(comments);
      }
    }).catch(error => {
      if (dialogVersion === version) $('detailHistory').textContent = error.message || 'Verlauf konnte nicht geladen werden.';
    });
    $('detailForm').addEventListener('submit', async event => {
      event.preventDefault();
      if (pending.has(id) || loading) return;
      const values = { status: $('detailStatus').value, priority: $('detailPriority').value, comment: $('detailComment').value.trim() };
      const button = event.currentTarget.querySelector('[type="submit"]');
      pending.add(id); button.disabled = true;
      try {
        await request(`/api/features/${id}`, { method: 'PATCH', body: JSON.stringify(values) });
        const current = items.find(x => x.id === id);
        if (current) Object.assign(current, { status: values.status, priority: values.priority, updated_at: new Date().toISOString() });
        histories.delete(id);
        renderStats(); render();
        if (dialogVersion === version) closeDialog();
        toast('Feature gespeichert.');
      } catch (error) { if (dialogVersion === version) formError(error.message); else toast(error.message); }
      finally { pending.delete(id); button.disabled = false; }
    });
  }
  async function moveCard(id, status) {
    const item = items.find(x => x.id === id);
    if (!item || !statuses[status] || item.status === status || pending.has(id) || loading) return;
    const previous = item.status;
    pending.add(id);
    item.status = status;
    renderStats(); render();
    try {
      await request(`/api/features/${id}`, { method: 'PATCH', body: JSON.stringify({ status }) });
      histories.delete(id);
      toast(`#${id} nach „${statuses[status].label}“ verschoben.`);
    } catch (error) {
      item.status = previous;
      toast(error.message || 'Verschieben fehlgeschlagen.');
    } finally {
      pending.delete(id);
      renderStats(); render();
    }
  }

  $('statusFilter').insertAdjacentHTML('beforeend', options(statuses));
  $('priorityFilter').insertAdjacentHTML('beforeend', options(priorities));
  $('columnNav').innerHTML = Object.entries(statuses).map(([key, status]) =>
    `<button type="button" data-jump="${key}">${status.label}</button>`
  ).join('');
  $('columnNav').addEventListener('click', event => {
    const button = event.target.closest('[data-jump]');
    if (!button) return;
    const column = $('kanban').querySelector(`[data-status="${button.dataset.jump}"]`);
    const board = $('kanban');
    if (column) board.scrollTo({ left: board.scrollLeft + column.getBoundingClientRect().left - board.getBoundingClientRect().left,
      behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
  });
  $('newFeature').addEventListener('click', openNew);
  $('refreshBoard').addEventListener('click', load);
  $('boardView').addEventListener('click', () => setView('board'));
  $('listView').addEventListener('click', () => setView('list'));
  $('boardSearch').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(render, 140);
  });
  ['statusFilter', 'priorityFilter', 'sortOrder'].forEach(id => $(id).addEventListener('change', render));
  $('resetFilters').addEventListener('click', () => {
    $('boardSearch').value = ''; $('statusFilter').value = ''; $('priorityFilter').value = '';
    render();
  });
  [$('kanban'), $('featureList')].forEach(container => container.addEventListener('click', event => {
    const button = event.target.closest('[data-open]');
    if (button && validId(button.dataset.open)) openDetail(Number(button.dataset.open));
  }));
  const board = $('kanban');
  function clearDrop() {
    board.querySelectorAll('.is-drop, .is-dragging').forEach(el => el.classList.remove('is-drop', 'is-dragging'));
  }
  board.addEventListener('dragstart', event => {
    const card = event.target.closest('.fb-card');
    if (!card || !validId(card.dataset.id) || pending.has(Number(card.dataset.id))) { event.preventDefault(); return; }
    draggedId = Number(card.dataset.id);
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', String(draggedId));
    card.classList.add('is-dragging');
  });
  board.addEventListener('dragover', event => {
    const column = event.target.closest('.fb-column');
    if (draggedId === null || !column) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    board.querySelectorAll('.is-drop').forEach(el => { if (el !== column) el.classList.remove('is-drop'); });
    column.classList.add('is-drop');
  });
  board.addEventListener('dragleave', event => {
    const column = event.target.closest('.fb-column');
    if (column && !column.contains(event.relatedTarget)) column.classList.remove('is-drop');
  });
  board.addEventListener('drop', event => {
    const column = event.target.closest('.fb-column');
    if (draggedId === null || !column) return;
    event.preventDefault();
    const id = draggedId; draggedId = null;
    clearDrop();
    moveCard(id, column.dataset.status);
  });
  board.addEventListener('dragend', () => { draggedId = null; clearDrop(); });
  document.addEventListener('keydown', event => {
    if ($('featureDialog').open || event.ctrlKey || event.metaKey || event.altKey
      || event.target.closest('input, textarea, select, [contenteditable="true"]')) return;
    if (event.key === '/') { event.preventDefault(); $('boardSearch').focus(); }
    if (event.key.toLowerCase() === 'n') { event.preventDefault(); openNew(); }
  });
  render();
  load();
})();
