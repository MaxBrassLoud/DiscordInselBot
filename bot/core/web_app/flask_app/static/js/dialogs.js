(() => {
  let activeDialog = null;

  function showDialog({title, message, confirmText = 'Okay', cancelText, danger = false}) {
    if (activeDialog) activeDialog.close(false);

    const dialog = document.createElement('dialog');
    dialog.className = 'bot-dialog';
    dialog.setAttribute('aria-labelledby', 'botDialogTitle');
    dialog.innerHTML = `
      <form method="dialog" class="bot-dialog-card">
        <div class="bot-dialog-mark" aria-hidden="true">${danger ? '!' : '🏝️'}</div>
        <p class="bot-dialog-eyebrow">INSEL BOT</p>
        <h2 id="botDialogTitle"></h2>
        <p class="bot-dialog-message"></p>
        <div class="bot-dialog-actions"></div>
      </form>`;
    dialog.querySelector('h2').textContent = title;
    dialog.querySelector('.bot-dialog-message').textContent = message;
    const actions = dialog.querySelector('.bot-dialog-actions');

    const previousFocus = document.activeElement;
    let settle;
    const result = new Promise(resolve => { settle = resolve; });
    const finish = value => {
      if (activeDialog?.element === dialog) activeDialog = null;
      if (dialog.open) dialog.close();
      dialog.remove();
      if (previousFocus?.isConnected) previousFocus.focus();
      settle(value);
    };

    if (cancelText) {
      const cancel = document.createElement('button');
      cancel.className = 'button button-secondary';
      cancel.type = 'button';
      cancel.textContent = cancelText;
      cancel.addEventListener('click', () => finish(false));
      actions.append(cancel);
    }
    const accept = document.createElement('button');
    accept.className = `button ${danger ? 'button-danger' : 'button-primary'}`;
    accept.type = 'button';
    accept.textContent = confirmText;
    accept.addEventListener('click', () => finish(true));
    actions.append(accept);

    dialog.addEventListener('cancel', event => {
      event.preventDefault();
      finish(false);
    });
    dialog.addEventListener('click', event => {
      if (event.target === dialog) finish(false);
    });
    document.body.append(dialog);
    activeDialog = {element: dialog, close: finish};
    dialog.showModal();
    accept.focus();
    return result;
  }

  window.botConfirm = (message, options = {}) => showDialog({
    title: options.title || 'Bist du sicher?', message,
    confirmText: options.confirmText || 'Bestätigen',
    cancelText: options.cancelText || 'Abbrechen', danger: Boolean(options.danger),
  });
  window.botAlert = (message, options = {}) => showDialog({
    title: options.title || 'Hinweis', message,
    confirmText: options.confirmText || 'Verstanden', danger: Boolean(options.danger),
  });
})();
