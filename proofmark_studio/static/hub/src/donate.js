(() => {
  const form = document.querySelector('#donation');
  const amount = form.querySelector('#donateAmount');
  const submit = form.querySelector('#proceedDonateBtn');
  const error = form.querySelector('#donateError');
  const presets = form.querySelectorAll('[data-amount]');
  const timeoutMs = 20000;
  let attempt;

  function setPending(pending) {
    for (const control of form.elements) control.disabled = pending;
    submit.textContent = pending ? 'Opening Stripe…' : 'Continue to Stripe';
  }

  function showError(message) {
    error.textContent = message;
    error.hidden = false;
  }

  function syncAmount() {
    error.hidden = true;
    for (const button of presets) {
      button.setAttribute('aria-pressed', String(Number(amount.value) === Number(button.dataset.amount)));
    }
  }

  amount.addEventListener('input', syncAmount);
  presets.forEach(button => button.addEventListener('click', () => {
    amount.value = button.dataset.amount;
    syncAmount();
  }));

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled) return;
    if (!amount.checkValidity() || !/^\d+(\.\d{1,2})?$/.test(amount.value)) {
      showError('Enter $1 to $500 with up to two decimal places.');
      amount.focus();
      return;
    }
    error.hidden = true;
    setPending(true);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      attempt ||= crypto.randomUUID?.();
      const headers = { 'Content-Type': 'application/json' };
      if (attempt) headers['Idempotency-Key'] = attempt;
      const response = await fetch('/text/api/create-checkout-session', {
        method: 'POST', redirect: 'error', signal: controller.signal,
        headers,
        body: JSON.stringify({ amount: Number(amount.value) }),
      });
      const data = await response.json();
      if (!response.ok || typeof data.url !== 'string' || !data.url.startsWith('https://checkout.stripe.com/')) {
        throw new Error('Unavailable checkout');
      }
      attempt = null;
      location.assign(data.url);
    } catch {
      setPending(false);
      showError('Could not open Stripe. Please try again.');
      submit.focus();
    } finally {
      clearTimeout(timer);
    }
  });

  setPending(false);
  window.addEventListener('pageshow', event => {
    if (!event.persisted) return;
    setPending(false);
    syncAmount();
  });
})();
