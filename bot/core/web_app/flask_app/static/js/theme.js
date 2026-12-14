/* Insel Bot theme controller. Loaded synchronously in the document head so a
   saved preference is applied before the first paint. */
(function () {
  'use strict';

  var storageKey = 'insel-bot-theme';
  var root = document.documentElement;

  function preferredTheme() {
    try {
      var saved = window.localStorage.getItem(storageKey);
      if (saved === 'light' || saved === 'dark') return saved;
    } catch (_) { /* Storage can be unavailable in private contexts. */ }
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches
      ? 'dark'
      : 'light';
  }

  function applyTheme(theme, persist) {
    root.dataset.theme = theme;
    root.style.colorScheme = theme;
    if (persist) {
      try { window.localStorage.setItem(storageKey, theme); } catch (_) {}
    }
    document.querySelectorAll('[data-theme-toggle]').forEach(function (button) {
      var isDark = theme === 'dark';
      button.setAttribute('aria-pressed', String(isDark));
      button.setAttribute('aria-label', isDark ? 'Helles Design aktivieren' : 'Dunkles Design aktivieren');
      var label = button.querySelector('[data-theme-label]');
      if (label) label.textContent = isDark ? 'Hell' : 'Dunkel';
    });
  }

  applyTheme(preferredTheme(), false);

  window.InselTheme = {
    current: function () { return root.dataset.theme || preferredTheme(); },
    toggle: function () {
      applyTheme((root.dataset.theme || preferredTheme()) === 'dark' ? 'light' : 'dark', true);
    },
    set: function (theme) {
      if (theme === 'light' || theme === 'dark') applyTheme(theme, true);
    }
  };

  document.addEventListener('DOMContentLoaded', function () {
    applyTheme(root.dataset.theme || preferredTheme(), false);
    document.querySelectorAll('[data-theme-toggle]').forEach(function (button) {
      button.addEventListener('click', window.InselTheme.toggle);
    });
  });
}());
