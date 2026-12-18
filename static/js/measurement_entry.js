// Measurement entry: keyboard flow for the barcode scanner and the measuring device.
// Both send Tab after each reading. Tab after the barcode loads the article's elements,
// Tab moves from element to element, and Tab after the last element asks to save.
// Enter behaves like Tab. F2 = new article, F3 = change employee, F4 = note.
// Opened from the MES (form data-launch, mes/views.py): employee and article are locked, F2 and F3
// do nothing, and after the save the window tells the MES page and closes.
// The colours of values within and outside tolerance come from tolerance.js and the limit of one
// decimal place from decimal_input.js, both loaded before this file.
(function () {
  const form = document.getElementById('entry-form');
  const employee = document.getElementById('employee_number');
  const barcode = document.getElementById('barcode');
  const panel = document.getElementById('article-panel');
  const modalElement = document.getElementById('confirm-modal');
  const modal = new bootstrap.Modal(modalElement);
  const summary = document.getElementById('confirm-summary');
  const emptyMessage = document.getElementById('confirm-empty');
  const saveButton = document.getElementById('confirm-save');
  const namesSwitch = document.getElementById('show-element-names');
  const message = document.getElementById('entry-message');
  const LABELS_KEY = 'misure.showElementNames';
  const launchMode = form.dataset.launch !== undefined;
  // The MES page learns that the measurement was saved; the window then closes
  const LAUNCH_CLOSE_DELAY_MS = 2000;
  let saving = false;
  // A save request is on its way: no second save (Enter pressed again on a slow server)
  let busy = false;
  // Barcode of the article loaded or being loaded: the same barcode is not loaded twice in a row
  let loadedBarcode = '';

  // Element codes (default) or names; the choice is remembered in this browser
  function showElementNames(show) {
    form.classList.toggle('show-element-names', show);
    form.classList.toggle('show-element-codes', !show);
    namesSwitch.checked = show;
  }

  try {
    showElementNames(localStorage.getItem(LABELS_KEY) === '1');
  } catch (error) {
    showElementNames(false);
  }

  namesSwitch.addEventListener('change', () => {
    showElementNames(namesSwitch.checked);
    try {
      localStorage.setItem(LABELS_KEY, namesSwitch.checked ? '1' : '0');
    } catch (error) {
      // Not remembered, but the switch still works for this page
    }
    // Back to where the employee was typing
    const inputs = elementInputs();
    focusAndSelect(inputs[0] || barcode);
  });

  function elementInputs() {
    return Array.from(panel.querySelectorAll('.element-input'));
  }

  function focusAndSelect(input) {
    if (input) {
      input.focus();
      input.select();
    }
  }

  // Note of the measurement: Tab never lands on it. F4 (or a click) goes there, Enter, Tab or Esc
  // goes back to the element the employee was at.
  let lastElementInput = null;

  function noteInput() {
    return panel.querySelector('#note');
  }

  function focusNote() {
    const note = noteInput();
    if (note) {
      note.focus();
    }
  }

  function leaveNote() {
    const inputs = elementInputs();
    const back = inputs.includes(lastElementInput) ? lastElementInput : inputs[0];
    if (back) {
      back.focus();
    }
  }

  panel.addEventListener('focusin', (event) => {
    if (event.target.classList.contains('element-input')) {
      lastElementInput = event.target;
    }
  });

  function newArticle() {
    barcode.value = '';
    loadedBarcode = '';
    panel.replaceChildren();
    message.replaceChildren();
    barcode.focus();
  }

  function showError(text) {
    const alert = document.createElement('div');
    alert.className = 'alert alert-danger fw-semibold';
    alert.textContent = text;
    message.replaceChildren(alert);
  }

  function changeEmployee() {
    employee.value = '';
    employee.focus();
  }

  function askToSave() {
    if (busy) {
      return;
    }
    // The last field still has the cursor: its value is not formatted yet
    elementInputs().forEach(window.oneDecimal.format);
    const filled = elementInputs().filter((input) => input.value.trim() !== '');
    summary.replaceChildren(...filled.map((input) => {
      const row = document.createElement('tr');
      const label = document.createElement('th');
      label.textContent = namesSwitch.checked ? input.dataset.name : input.dataset.code;
      const value = document.createElement('td');
      // Green or red as the field itself (static/js/tolerance.js)
      const tolerance = window.toleranceColour.status(input);
      value.className = tolerance ? `text-end tolerance-${tolerance}` : 'text-end';
      value.textContent = `${input.value.trim()} ${input.dataset.unit}`;
      row.append(label, value);
      return row;
    }));
    const note = noteInput();
    if (note && note.value.trim() !== '') {
      const row = document.createElement('tr');
      const label = document.createElement('th');
      label.textContent = note.dataset.label;
      const text = document.createElement('td');
      text.className = 'text-end';
      text.textContent = note.value.trim();
      row.append(label, text);
      summary.append(row);
    }
    emptyMessage.hidden = filled.length > 0;
    saveButton.disabled = filled.length === 0;
    modal.show();
  }

  if (!launchMode) {
    document.getElementById('new-article').addEventListener('click', newArticle);
    document.getElementById('change-employee').addEventListener('click', changeEmployee);
  }

  document.addEventListener('keydown', (event) => {
    if (modalElement.classList.contains('show')) {
      return;
    }
    if (event.key === 'F2') {
      event.preventDefault();
      if (!launchMode) {
        newArticle();
      }
    } else if (event.key === 'F3') {
      event.preventDefault();
      if (!launchMode) {
        changeEmployee();
      }
    } else if (event.key === 'F4' && noteInput()) {
      event.preventDefault();
      focusNote();
    }
  });

  form.addEventListener('keydown', (event) => {
    // Enter in the note must not submit the form: it goes back to the elements, as Tab and Esc do
    if (event.target === noteInput()) {
      if (event.key === 'Enter' || event.key === 'Escape' || (event.key === 'Tab' && !event.shiftKey)) {
        event.preventDefault();
        leaveNote();
      }
      return;
    }
    if ((event.key !== 'Tab' && event.key !== 'Enter') || event.shiftKey) {
      return;
    }
    const target = event.target;
    if (target === employee && event.key === 'Enter') {
      event.preventDefault();
      barcode.focus();
      return;
    }
    if (target === barcode && event.key === 'Enter') {
      // Tab triggers loading through the change event when the field is left;
      // Enter keeps the cursor here, so load explicitly
      event.preventDefault();
      htmx.trigger(barcode, 'change');
      return;
    }
    const inputs = elementInputs();
    const index = inputs.indexOf(target);
    if (index === -1) {
      return;
    }
    if (index === inputs.length - 1) {
      event.preventDefault();
      askToSave();
    } else if (event.key === 'Enter') {
      event.preventDefault();
      focusAndSelect(inputs[index + 1]);
    }
  });

  modalElement.addEventListener('shown.bs.modal', () => {
    if (!saveButton.disabled) {
      saveButton.focus();
    }
  });

  modalElement.addEventListener('hidden.bs.modal', () => {
    if (!saving) {
      // Back to the last element to correct values
      const inputs = elementInputs();
      focusAndSelect(inputs[inputs.length - 1]);
    }
    saving = false;
  });

  saveButton.addEventListener('click', () => {
    if (busy) {
      return;
    }
    saving = true;
    modal.hide();
    form.requestSubmit();
  });

  // After the panel is replaced: cursor to the field with the error, otherwise to the first element
  document.body.addEventListener('htmx:afterSwap', (event) => {
    if (event.detail.target !== panel) {
      return;
    }
    const launchSaved = panel.querySelector('[data-launch-saved]');
    if (launchSaved) {
      finishLaunch(launchSaved.dataset.launchSaved);
      return;
    }
    const errorField = panel.querySelector('[data-focus]');
    if (errorField && errorField.dataset.focus) {
      focusAndSelect(document.getElementById(errorField.dataset.focus));
      return;
    }
    const inputs = elementInputs();
    // Values kept after a refused save (another field was wrong) get their colour back
    window.toleranceColour.showAll(panel);
    const note = noteInput();
    const invalidNote = note && note.classList.contains('is-invalid') ? note : null;
    focusAndSelect(inputs.find((input) => input.classList.contains('is-invalid')) || invalidNote || inputs[0]);
  });

  // The MES page (mes/views.py) waits for this message before the employee may go on. Any origin:
  // the message only carries the MES's own reference, and the page checks where it comes from.
  function finishLaunch(mesReference) {
    if (window.opener) {
      window.opener.postMessage({ type: 'misure:saved', mes_reference: mesReference }, '*');
    }
    setTimeout(() => window.close(), LAUNCH_CLOSE_DELAY_MS);
  }

  document.body.addEventListener('htmx:beforeRequest', (event) => {
    const source = event.detail.elt;
    if (source === barcode) {
      // Enter loads explicitly; when the cursor then leaves the field, the browser reports
      // a change once more. That second load would wipe values typed in the meantime.
      if (barcode.value === loadedBarcode) {
        event.preventDefault();
        return;
      }
      loadedBarcode = barcode.value;
    } else if (source === form) {
      busy = true;
    }
  });

  document.body.addEventListener('htmx:afterRequest', (event) => {
    const source = event.detail.elt;
    if (source === form) {
      busy = false;
    }
    if (source !== form && source !== barcode) {
      return;
    }
    if (event.detail.successful) {
      message.replaceChildren();
    } else if (source === barcode) {
      // Not loaded: the same barcode can be tried again
      loadedBarcode = '';
    }
  });

  // Server error or no connection: the panel and the entered values stay, the message says what
  // was not done. A save that failed must not look like a successful one.
  function requestFailed(event, offline) {
    const source = event.detail.elt;
    if (source === form) {
      if (offline) {
        showError(message.dataset.saveOffline);
      } else if (event.detail.xhr.status === 403) {
        // Refused (page out of date, see csrf.js): saving again would be refused again
        showError(message.dataset.saveRefused);
      } else {
        showError(message.dataset.saveError);
      }
      const inputs = elementInputs();
      focusAndSelect(inputs[inputs.length - 1]);
    } else if (source === barcode) {
      showError(offline ? message.dataset.loadOffline : message.dataset.loadError);
    }
  }

  document.body.addEventListener('htmx:responseError', (event) => requestFailed(event, false));
  document.body.addEventListener('htmx:sendError', (event) => requestFailed(event, true));
})();
