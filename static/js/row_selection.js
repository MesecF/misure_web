// Selecting table rows by their checkbox (nominal values list and copy). A click anywhere on a row (not on
// a link or button) selects or deselects it. Shift + click selects all rows from the row clicked before to
// this one, as in Excel. A checkbox in the header (selectAll) selects the whole page. Disabled checkboxes
// are left alone. onChange is called after every change.
window.rowSelection = function (container, boxSelector, selectAll, onChange) {
  const boxes = Array.from(container.querySelectorAll(boxSelector));
  const enabled = () => boxes.filter((box) => !box.disabled);
  // Index of the row clicked last without Shift: where a Shift + click range starts
  let anchor = null;

  function refresh() {
    boxes.forEach((box) => box.closest('tr').classList.toggle('table-active', box.checked));
    const usable = enabled();
    const ticked = usable.filter((box) => box.checked).length;
    if (selectAll) {
      selectAll.checked = usable.length > 0 && ticked === usable.length;
      selectAll.indeterminate = ticked > 0 && ticked < usable.length;
    }
    if (onChange) {
      onChange();
    }
  }

  function rowBox(target) {
    const row = target.closest('tbody tr');
    return row ? row.querySelector(boxSelector) : null;
  }

  container.addEventListener('click', (event) => {
    const box = rowBox(event.target);
    if (!box || box.disabled || event.target.closest('a, button, label')) {
      return;
    }
    const index = boxes.indexOf(box);
    if (event.shiftKey && anchor !== null && anchor !== index) {
      const [first, last] = anchor < index ? [anchor, index] : [index, anchor];
      boxes.slice(first, last + 1).forEach((other) => {
        if (!other.disabled) {
          other.checked = true;
        }
      });
    } else {
      // A click on the checkbox itself was already applied by the browser
      if (event.target !== box) {
        box.checked = !box.checked;
      }
      anchor = index;
    }
    refresh();
  });

  // Shift + click would otherwise select the text between the two rows
  container.addEventListener('mousedown', (event) => {
    if (event.shiftKey && rowBox(event.target) && !event.target.closest('a, button, input')) {
      event.preventDefault();
    }
  });

  if (selectAll) {
    selectAll.addEventListener('change', () => {
      enabled().forEach((box) => {
        box.checked = selectAll.checked;
      });
      refresh();
    });
  }

  // The browser may keep ticks when the page is reloaded
  refresh();
  return {boxes, refresh};
};
