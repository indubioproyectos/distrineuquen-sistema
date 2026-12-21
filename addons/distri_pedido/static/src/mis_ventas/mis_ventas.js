/* «Mis ventas» (19.0.1.129.18, views/mis_ventas_app.xml,
 * controllers/mis_ventas.py). Uses the kit (../kit/dn.js, window.DN). Read
 * only: nothing is sent but the filters (plain links and a GET form).
 *
 * - [data-mv-buscar]: filters the loaded cards by order number or customer
 *   as you type and recomputes the totals (of the cards shown; emptied, the
 *   server totals of the whole period come back, 19.0.1.129.132; the cards
 *   are one page of the period, 19.0.1.129.133). 19.0.1.129.109: Enter sends the
 *   search to the server, which looks in every date (the loaded cards are
 *   only the chosen period); [data-mv-enter] says so while the typed text
 *   is not the one the server searched.
 * - [data-mv-vendedor] (Gerencia): picking a seller reloads the page.
 */
(function () {
  'use strict';

  function money(n) {
    // same as models/reparto.py _money: «$ 62.300», «$ 62.300,50»
    var parts = (Math.round((n || 0) * 100) / 100).toFixed(2).split('.');
    var whole = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    return '$ ' + whole + (parts[1] === '00' ? '' : ',' + parts[1]);
  }

  function norm(text) {
    return (text || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  }

  function start() {
    var input = DN.$('[data-mv-buscar]');
    var cards = DN.$$('.mv-card');
    var nada = DN.$('[data-mv-nada]');
    var enter = DN.$('[data-mv-enter]');
    var sent = input ? input.value.trim() : '';
    var typed = sent;

    function set(sel, value) {
      var el = DN.$(sel);
      if (el) { el.textContent = value; }
    }

    // 19.0.1.129.132: the server totals count the whole period, also the
    // orders past the cards drawn; with nothing typed they come back as sent
    var server = {};
    ['[data-mv-n]', '[data-mv-importe]', '[data-mv-cobrado]', '[data-mv-acobrar]'].forEach(
      function (sel) { var el = DN.$(sel); server[sel] = el ? el.textContent : ''; });

    function apply() {
      typed = input ? input.value.trim() : '';
      var words = norm(typed).split(/\s+/).filter(Boolean);
      if (!words.length) {
        cards.forEach(function (card) { card.hidden = false; });
        Object.keys(server).forEach(function (sel) { set(sel, server[sel]); });
        if (nada) { nada.hidden = true; }
        if (enter) { enter.hidden = !typed || typed === sent; }
        return;
      }
      var n = 0, importe = 0, facturado = 0, acobrar = 0, shown = 0;
      cards.forEach(function (card) {
        var text = norm(card.getAttribute('data-buscar'));
        var ok = words.every(function (w) { return text.indexOf(w) !== -1; });
        card.hidden = !ok;
        if (!ok) { return; }
        shown += 1;
        if (card.hasAttribute('data-cancelado')) { return; }
        n += 1;
        importe += parseFloat(card.getAttribute('data-importe')) || 0;
        facturado += parseFloat(card.getAttribute('data-facturado')) || 0;
        acobrar += parseFloat(card.getAttribute('data-acobrar')) || 0;
      });
      set('[data-mv-n]', String(n));
      set('[data-mv-importe]', money(importe));
      set('[data-mv-cobrado]', money(facturado - acobrar));
      set('[data-mv-acobrar]', money(acobrar));
      if (nada) { nada.hidden = !(words.length && cards.length && shown === 0); }
      if (enter) { enter.hidden = !typed || typed === sent; }
    }

    if (input) {
      input.addEventListener('input', apply);
      input.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.keyCode === 13) {
          ev.preventDefault();
          input.blur();
          // a changed search goes to the server (every date; emptied: back
          // to the period); the same text only closes the phone keyboard
          if (typed !== sent && input.form) { input.form.submit(); }
        }
      });
    }

    var vendedor = DN.$('[data-mv-vendedor]');
    if (vendedor && vendedor.form) {
      vendedor.addEventListener('change', function () { vendedor.form.submit(); });
    }
  }

  if (window.DN && DN.ready) { start(); } else { document.addEventListener('dn:ready', start); }
})();
