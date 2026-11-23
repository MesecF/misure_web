// Fields for measured values (input[data-one-decimal]) hold a number with one decimal place.
// While typing, anything but digits and one decimal separator (comma or point) is dropped, and so
// are digits after the first decimal (12.50 from a measuring device becomes 12.5). The whole part is
// left as it is: a barcode scanned into the field must stay an obvious error, refused by the server.
// When the field is left, the value is completed to one decimal (35 becomes 35.0).
// Works for fields loaded later too (measurement entry).
window.oneDecimal = (function () {
  const SELECTOR = 'input[data-one-decimal]';

  // Decimal separator of the page's language, used when a whole number is completed
  const localSeparator = (() => {
    try {
      const separator = new Intl.NumberFormat(document.documentElement.lang).format(1.5).charAt(1);
      return separator === ',' ? ',' : '.';
    } catch (error) {
      return '.';
    }
  })();

  function limit(input) {
    const cleaned = input.value.replace(/[^\d.,]/g, '');
    const position = cleaned.search(/[.,]/);
    const limited = position === -1
      ? cleaned
      : cleaned.slice(0, position + 1) + cleaned.slice(position + 1).replace(/[.,]/g, '').slice(0, 1);
    if (limited !== input.value) {
      input.value = limited;
    }
  }

  function format(input) {
    const match = input.value.trim().match(/^(\d+)(?:([.,])(\d)?)?$/);
    if (match) {
      input.value = `${match[1]}${match[2] || localSeparator}${match[3] || '0'}`;
    }
  }

  document.addEventListener('input', (event) => {
    if (event.target.matches(SELECTOR)) {
      limit(event.target);
    }
  });

  document.addEventListener('focusout', (event) => {
    if (event.target.matches(SELECTOR)) {
      format(event.target);
    }
  });

  return { limit, format };
})();
