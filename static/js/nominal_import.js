// Nominal values list: selecting article-colours for the import (static/js/row_selection.js) and asking
// before it starts.
(function () {
  const form = document.getElementById('nominal-import-form');
  const selection = window.rowSelection(form, '.select-colour', document.getElementById('select-page'));

  form.addEventListener('submit', (event) => {
    if (!selection.boxes.some((box) => box.checked)) {
      event.preventDefault();
      alert(form.dataset.none);
    } else if (!confirm(form.dataset.confirm)) {
      event.preventDefault();
    }
  });
})();
