(() => {
  const dialog = document.getElementById('request-loading');
  if (!dialog || typeof dialog.showModal !== 'function') return;

  const title = document.getElementById('request-loading-title');
  const detail = document.getElementById('request-loading-detail');
  const hint = document.getElementById('request-loading-hint');
  let activeForm = null;
  let submitter = null;
  let timer = null;

  function reset() {
    window.clearTimeout(timer);
    if (dialog.open) dialog.close();
    if (activeForm) activeForm.removeAttribute('aria-busy');
    if (submitter) submitter.removeAttribute('aria-disabled');
    activeForm = null;
    submitter = null;
    hint.hidden = true;
    hint.textContent = '';
  }

  document.addEventListener('submit', (event) => {
    if (activeForm) {
      event.preventDefault();
      return;
    }
    const form = event.target;
    if (event.defaultPrevented || !form.matches('form[data-loading]')) return;

    title.textContent = form.dataset.loading;
    detail.textContent = form.dataset.loadingDetail || '';
    detail.hidden = !detail.textContent;
    dialog.showModal();
    activeForm = form;
    submitter = event.submitter;
    form.setAttribute('aria-busy', 'true');
    // Keep successful form controls enabled so native submission retains its payload.
    if (submitter) submitter.setAttribute('aria-disabled', 'true');
    if (form.hasAttribute('data-loading-long')) {
      timer = window.setTimeout(() => {
        hint.hidden = false;
        hint.textContent = 'Large tournaments can take a minute or two.';
      }, 8000);
    }
    // Allow the normal navigation and existing server redirects to finish the request.
  });

  // Escape must not dismiss the indicator while the request is still running.
  dialog.addEventListener('cancel', (event) => event.preventDefault());
  // Back/forward cache can restore this document in its pending state.
  window.addEventListener('pageshow', reset);
})();
