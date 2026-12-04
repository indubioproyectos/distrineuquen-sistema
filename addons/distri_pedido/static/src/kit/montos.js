/* One rule for amounts typed by people (19.0.1.129.108, finding H-19).
 * The JavaScript twin of models/montos.py: same rule, same test table.
 * Loaded on every kit page (dn_head, before dn.js), on /cobro and in the
 * driver app; exposes window.DNMonto. Pure functions first (node can
 * require this file: module.exports), then the question on the screen.
 *
 * The rule (Argentine convention: «.» groups thousands, «,» marks cents):
 *   "$", spaces and a leading "-" are allowed; nothing else but digits,
 *   "." and ",".
 *   With one comma:
 *     1 or 2 digits after it  -> cents; before it plain digits or dotted
 *                                thousands: "25000,5" 25000.5, "25.000,50" 25000.5
 *     exactly 3 digits after it, no dot before -> AMBIGUOUS: «25,000» may be
 *                                $ 25.000 or $ 25. Never guessed: the screen
 *                                asks «¿Quisiste decir $ 25.000 o $ 25?» and
 *                                the server refuses it too.
 *     anything else           -> invalid ("1.250,000", "25,", ",5", "1,5,0")
 *   Without a comma:
 *     plain digits            -> "25000" 25000
 *     dotted thousands        -> "25.000" 25000, "1.500" 1500 (not ambiguous:
 *                                a dot + three digits is always thousands)
 *     one dot + 1-2 digits after 4+ digits -> decimal (PC keypad): "1500.5"
 *     anything else           -> invalid ("1.5", "12.50", "1,500.50")
 *   Rounded to cents. Empty -> estado 'vacio'.
 *
 * Test table (mirrors tests/test_v129_108_montos.py; run with
 * `node tests/js/test_montos.js`):
 *   "25000" 25000 | "25.000" 25000 | "25.000,50" 25000.5 | "25000,5" 25000.5
 *   "$ 25.000" 25000 | "1.234.567,89" 1234567.89 | "1,5" 1.5 | "25,00" 25
 *   "1500.5" 1500.5 | "-25.000" -25000 | "" vacio | "  " vacio
 *   "25,000" ambiguo [25000, 25] | "1,500" ambiguo [1500, 1.5]
 *   "0,500" ambiguo [500, 0.5] | "-1,500" ambiguo [-1500, -1.5]
 *   invalid: "abc" "1.5" "12.50" "1.250,000" "1,500.50" "25," ",5"
 *            "1,5,0" "1.50.0" "25.00.000" "-" "1e5" "0x10"
 *
 * API
 *   DNMonto.leer(text)      {estado: 'ok'|'vacio'|'ambiguo'|'invalido',
 *                            valor, opciones: [miles, decimal]}
 *   DNMonto.valor(text)     the number, or NaN (empty, ambiguous, invalid)
 *   DNMonto.numero(n)       "25.000" / "25.000,50" (es-AR, no sign of money)
 *   DNMonto.formato(n)      "$ 25.000" / "$ 25.000,50"
 *   DNMonto.pregunta(text)  «¿Quisiste decir $ 25.000 o $ 25?»
 *   DNMonto.revisar(inputs) Promise<boolean>: asks, one by one, about every
 *                           ambiguous input; the answer is written back as
 *                           an unambiguous text ("25000" / "25") and an
 *                           'input' event is sent. false = the user chose
 *                           «Corregir» (focus goes to that input): do not save.
 *   DNMonto.campos(el)      the amount inputs of el (inputmode="decimal",
 *                           not data-dn-no-monto)
 *   DNMonto.antes(el)       revisar(campos(el)): call before sending a form
 *   DNMonto.hayAmbiguo(el)  some amount input of el needs the question
 */
(function (root) {
  'use strict';
  var THOUSANDS = /^\d{1,3}(\.\d{3})+$/;
  var DIGITS = /^\d+$/;
  var DOT_DECIMAL = /^\d{4,}\.\d{1,2}$/;
  var STRIP = /[\s  $]/g;

  function r2(n) { return Math.round(n * 100) / 100; }

  function entero(parte) {
    if (DIGITS.test(parte)) { return parseInt(parte, 10); }
    if (THOUSANDS.test(parte)) { return parseInt(parte.replace(/\./g, ''), 10); }
    return null;
  }

  function leer(value) {
    var bad = {estado: 'invalido', valor: NaN, opciones: null};
    if (value === null || value === undefined || value === false) { return {estado: 'vacio', valor: NaN, opciones: null}; }
    if (typeof value === 'number') {
      return isFinite(value) ? {estado: 'ok', valor: r2(value), opciones: null} : bad;
    }
    var text = String(value).replace(STRIP, '');
    if (!text) { return {estado: 'vacio', valor: NaN, opciones: null}; }
    var signo = 1;
    if (text.charAt(0) === '-') { signo = -1; text = text.slice(1); }
    if (!text || !/^[\d.,]+$/.test(text)) { return bad; }
    if (text.indexOf(',') !== -1) {
      var partes = text.split(',');
      if (partes.length !== 2) { return bad; }
      var e = entero(partes[0]);
      var d = partes[1];
      if (e === null || !DIGITS.test(d) || d.length > 3) { return bad; }
      if (d.length === 3) {
        if (partes[0].indexOf('.') !== -1) { return bad; }
        // the decimal reading in cents, as it would be stored
        return {estado: 'ambiguo', valor: NaN,
          opciones: [signo * (e * 1000 + parseInt(d, 10)), signo * r2(e + parseInt(d, 10) / 1000)]};
      }
      return {estado: 'ok', valor: r2(signo * (e + parseInt(d, 10) / Math.pow(10, d.length))), opciones: null};
    }
    if (DIGITS.test(text)) { return {estado: 'ok', valor: signo * parseInt(text, 10), opciones: null}; }
    if (THOUSANDS.test(text)) { return {estado: 'ok', valor: signo * parseInt(text.replace(/\./g, ''), 10), opciones: null}; }
    if (DOT_DECIMAL.test(text)) { return {estado: 'ok', valor: r2(signo * parseFloat(text)), opciones: null}; }
    return bad;
  }

  function valor(text) { var r = leer(text); return r.estado === 'ok' ? r.valor : NaN; }

  // es-AR by hand: phones without the es-AR locale showed «14,307.6»
  function numero(n) {
    n = r2(Number(n) || 0);
    var neg = n < 0;
    var abs = Math.abs(n);
    var ent = Math.floor(abs + 1e-9);
    var cents = Math.round((abs - ent) * 100);
    if (cents === 100) { ent += 1; cents = 0; }
    var s = String(ent).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    if (cents) { s += ',' + (cents < 10 ? '0' : '') + cents; }
    return (neg ? '-' : '') + s;
  }
  function formato(n) { return '$ ' + numero(n); }
  // what is written back into the input after the question: never ambiguous
  function escrito(n) { return numero(n).replace(/\./g, ''); }

  function pregunta(text) {
    var r = leer(text);
    if (r.estado !== 'ambiguo') { return ''; }
    return '¿Quisiste decir ' + formato(r.opciones[0]) + ' o ' + formato(r.opciones[1]) + '?';
  }

  var api = {leer: leer, valor: valor, numero: numero, formato: formato, escrito: escrito, pregunta: pregunta};

  // ------------------------------------------------------------ the question on the screen

  function h(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }

  // one ambiguous input -> Promise<boolean>; the kit's sheet when DN is on
  // the page, else a plain dialog of the same shape (/cobro, driver app)
  function preguntarUno(input) {
    var r = leer(input.value);
    var doc = root.document;
    return new Promise(function (resolve) {
      var el = doc.createElement('div');
      var kit = !!(root.DN && root.DN.sheet);
      el.className = kit ? 'dn-sheet dn-monto' : 'dn-monto dn-monto--solo';
      el.id = 'dn-monto';
      el.setAttribute('role', 'dialog');
      el.setAttribute('aria-modal', 'true');
      el.innerHTML = '<p class="dn-monto__q"><b>' + h(pregunta(input.value)) + '</b></p>' +
        '<p class="dn-monto__t">Escribiste «' + h(input.value) + '». La coma es solo para los centavos.</p>' +
        '<div class="dn-grid2">' +
        '<button type="button" class="dn-btn" data-i="0">' + h(formato(r.opciones[0])) + '</button>' +
        '<button type="button" class="dn-btn" data-i="1">' + h(formato(r.opciones[1])) + '</button></div>' +
        '<button type="button" class="dn-btn dn-btn--ghost" data-i="-1">Corregir</button>';
      var answer = -1;
      var scrim = null;
      function cerrar() {
        if (scrim) { scrim.remove(); }
        el.remove();
        if (answer >= 0) {
          input.value = escrito(r.opciones[answer]);
          try { input.dispatchEvent(new Event('input', {bubbles: true})); } catch (e) { /* old */ }
          resolve(true);
        } else {
          try { input.focus(); input.select(); } catch (e) { /* hidden */ }
          resolve(false);
        }
      }
      if (!kit) {
        // the same look without the kit: centred card over a dim page
        el.style.cssText = 'position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:10001;' +
          'background:#fff;color:#10243f;border-radius:14px;padding:18px;width:min(92vw,380px);' +
          'box-shadow:0 10px 40px rgba(0,0,0,.35);font:16px/1.4 system-ui,sans-serif';
        scrim = doc.createElement('div');
        scrim.style.cssText = 'position:fixed;inset:0;background:rgba(16,36,63,.45);z-index:10000';
        doc.body.appendChild(scrim);
        Array.prototype.forEach.call(el.querySelectorAll('button'), function (b) {
          b.style.cssText = 'display:block;width:100%;min-height:48px;margin-top:10px;border-radius:10px;' +
            'font:600 17px system-ui,sans-serif;border:2px solid #10243f;' +
            (b.getAttribute('data-i') === '-1' ? 'background:#fff;color:#10243f' : 'background:#10243f;color:#fff');
        });
      }
      doc.body.appendChild(el);
      var sheet = kit ? root.DN.sheet(el) : null;
      el.addEventListener('click', function (ev) {
        var b = ev.target.closest('button[data-i]');
        if (!b) { return; }
        answer = +b.getAttribute('data-i');
        if (sheet) { sheet.close(); } else { cerrar(); }
      });
      el.addEventListener('keydown', function (ev) { if (ev.key === 'Escape' && !sheet) { cerrar(); } });
      if (sheet) { sheet.onclose = cerrar; sheet.open(); } else { el.querySelector('button').focus(); }
    });
  }

  // every ambiguous input of the list, in order; stops at the first «Corregir»
  api.revisar = function (inputs) {
    var lista = Array.prototype.filter.call(inputs || [], function (i) {
      return i && !i.disabled && leer(i.value).estado === 'ambiguo';
    });
    return lista.reduce(function (p, input) {
      return p.then(function (ok) { return ok ? preguntarUno(input) : false; });
    }, Promise.resolve(true));
  };

  // the amount inputs of a form (or any element): inputmode="decimal",
  // unless marked data-dn-no-monto (a quantity)
  api.campos = function (el) {
    if (!el || !el.querySelectorAll) { return []; }
    return Array.prototype.slice.call(el.querySelectorAll('input[inputmode="decimal"]:not([data-dn-no-monto])'))
      .filter(function (i) { return !(i.closest && i.closest('[hidden]')); });
  };
  // before sending a form: true = nothing ambiguous left (asked if needed)
  api.antes = function (el) { return api.revisar(api.campos(el)); };
  // true when some amount input of `el` still needs the question
  api.hayAmbiguo = function (el) {
    return api.campos(el).some(function (i) { return !i.disabled && leer(i.value).estado === 'ambiguo'; });
  };

  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
  if (root) { root.DNMonto = api; }
}(typeof window !== 'undefined' ? window : null));
