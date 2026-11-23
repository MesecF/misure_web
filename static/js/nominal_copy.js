// Copying nominal values, choice of the target article-colours. Rows are selected as on the list
// (static/js/row_selection.js). All selected article-colours, also those selected on other pages or
// searches (hidden inputs), are shown as chips that can be removed.
(function () {
  const form = document.getElementById('nominal-copy-form');
  if (!form) {
    return;
  }
  const chips = document.getElementById('copy-chips');
  const count = document.getElementById('copy-count');
  let selection = null;

  function selected() {
    const hidden = Array.from(form.querySelectorAll('input.hidden-target'))
      .map((input) => ({label: input.dataset.label, remove: () => input.remove()}));
    const boxes = (selection ? selection.boxes : []).filter((box) => box.checked)
      .map((box) => ({label: box.dataset.label, remove: () => { box.checked = false; }}));
    return hidden.concat(boxes).sort((a, b) => a.label.localeCompare(b.label));
  }

  function render() {
    const items = selected();
    count.textContent = items.length;
    chips.replaceChildren(...items.map((item) => {
      const chip = document.createElement('span');
      chip.className = 'badge text-bg-primary d-inline-flex align-items-center gap-1';
      chip.textContent = item.label;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn-close btn-close-white';
      remove.style.fontSize = '0.6rem';
      remove.setAttribute('aria-label', `${chips.dataset.remove} ${item.label}`);
      remove.addEventListener('click', () => {
        item.remove();
        selection.refresh();
      });
      chip.append(remove);
      return chip;
    }));
  }

  selection = window.rowSelection(form, '.select-colour', document.getElementById('select-page'), render);
  // The first render inside rowSelection() ran before `selection` was set, so without the rows ticked on
  // this page (e.g. after "Select all other colours" or a search): render again now
  render();

  document.getElementById('copy-clear').addEventListener('click', () => {
    selected().forEach((item) => item.remove());
    selection.refresh();
  });

  form.addEventListener('submit', (event) => {
    if (event.submitter && event.submitter.id === 'copy-preview') {
      if (!form.querySelector('.copy-element:checked')) {
        event.preventDefault();
        alert(form.dataset.noElements);
      } else if (selected().length === 0) {
        event.preventDefault();
        alert(form.dataset.none);
      }
    }
  });
})();
