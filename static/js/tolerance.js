// Colouring of measured values against the tolerance of their nominal value.
// A field of an element with a nominal value carries the allowed range (data-low, data-high). When
// the cursor leaves it, it turns green (within tolerance, limits included) or red (outside). An empty
// field or one that is not a number gets no colour. Works inside every [data-tolerance-fields] block,
// also for fields loaded into it later (measurement entry).
window.toleranceColour = (function () {
  function clear(input) {
    input.classList.remove('in-tolerance', 'out-of-tolerance');
  }

  function show(input) {
    clear(input);
    const text = input.value.trim().replace(',', '.');
    // The same numbers the server accepts: one decimal place, more only as trailing zeros
    if (input.dataset.low === undefined || !/^\d{1,8}(\.\d0*)?$/.test(text)) {
      return;
    }
    // Tenths as whole numbers: 0.1 + 0.2 style rounding must not decide at the limit
    const tenths = (number) => Math.round(Number(number) * 10);
    const inside = tenths(text) >= tenths(input.dataset.low) && tenths(text) <= tenths(input.dataset.high);
    input.classList.add(inside ? 'in-tolerance' : 'out-of-tolerance');
  }

  // 'in', 'out' or '' (no nominal value, empty or not a number)
  function status(input) {
    show(input);
    if (input.classList.contains('in-tolerance')) {
      return 'in';
    }
    return input.classList.contains('out-of-tolerance') ? 'out' : '';
  }

  function showAll(container) {
    container.querySelectorAll('input[data-low]').forEach(show);
  }

  document.querySelectorAll('[data-tolerance-fields]').forEach((container) => {
    container.addEventListener('focusout', (event) => {
      if (event.target.matches('input[data-low]')) {
        show(event.target);
      }
    });
    // While the value is being changed the old colour would be misleading
    container.addEventListener('input', (event) => {
      if (event.target.matches('input[data-low]')) {
        clear(event.target);
      }
    });
    showAll(container);
  });

  return { show, clear, status, showAll };
})();
