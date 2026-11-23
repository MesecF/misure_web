// Copying nominal values, preview: "Copy" is possible after the confirmation that existing values will
// be overwritten, unless the existing values are kept.
(function () {
  const form = document.getElementById('nominal-copy-run');
  const confirmed = document.getElementById('confirmed');
  const button = document.getElementById('copy-run');
  if (!form || !confirmed || !button) {
    return;
  }
  function refresh() {
    const overwrite = form.querySelector('input[name="mode"]:checked').value === 'overwrite';
    document.getElementById('confirm-block').hidden = !overwrite;
    button.disabled = overwrite && !confirmed.checked;
  }
  form.addEventListener('change', refresh);
  refresh();
})();
