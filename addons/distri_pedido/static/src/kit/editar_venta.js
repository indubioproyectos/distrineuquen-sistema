/* 19.0.1.129.68 (venta-flexible) «Volver a borrador» on the kit
 * (controllers/editar_venta.py, views/fichas.xml ficha_editar).
 *
 * The form works without this file: a row at 0 leaves the sale and the
 * server does every sum and every check. With it:
 * - the total and the line under «Cobrado» follow what is typed;
 * - «Cobrado» follows the total while the sale was paid in full when the
 *   screen opened (the hidden `sigue`), until another amount is typed there
 *   (the same rule as the backend dialog, models/venta_flexible_pantalla.py);
 * - «Sacar» leaves a row at 0 (again: back to 1) and takes out a row that
 *   was just added;
 * - «Agregar producto» searches the products on sale (GET <productos>?q=)
 *   and adds the one tapped with the price of the sale's list.
 * - 19.0.1.129.71: the subtotal of each price list heading (a sale of more
 *   than one list, for gerencia / administración / sistemas) follows too;
 *   an added row goes at the end, outside the lists.
 * - 19.0.1.129.87: «Cliente» searches the customers the sale may go to
 *   (GET <clientes>?q=); the one tapped posts the form, which comes back
 *   with its delivery points and what the change does, to review it.
 * Rows are built with textContent: nothing of the data is parsed as HTML.
 */
(function () {
  'use strict';
  var form = document.getElementById('fi-editar');
  if (!form) { return; }
  var filas = document.getElementById('fi-filas');
  var total = document.getElementById('fi-total');
  var cobrado = document.getElementById('fi-cobrado');
  var sigue = document.getElementById('fi-sigue');
  var saldo = document.getElementById('fi-saldo');
  var buscar = document.getElementById('fi-q');
  var encontrados = document.getElementById('fi-encontrados');
  var DELAY = 250;

  function num(input) {
    var v = parseFloat(String(input.value).replace(',', '.'));
    return isFinite(v) ? v : 0;
  }
  function plata(v) {
    var neg = v < 0;
    var s = Math.round(Math.abs(v) * 100) / 100;
    var entero = Math.floor(s);
    var cent = Math.round((s - entero) * 100);
    var txt = String(entero).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    return (neg ? '-' : '') + '$ ' + txt + (cent ? ',' + (cent < 10 ? '0' : '') + cent : '');
  }
  function redondo(v) { return Math.round(v * 100) / 100; }
  function campo(row, name) { return row.querySelector('[name="' + name + '"]'); }

  // 19.0.1.129.71: the rows only (a sale of more than one price list has a
  // heading per list among them, with its subtotal)
  function lasFilas() { return filas.querySelectorAll('[data-fi-row]'); }
  function suma() {
    var t = 0;
    var porLista = {};
    Array.prototype.forEach.call(lasFilas(), function (row) {
      var monto = num(campo(row, 'cantidad')) * num(campo(row, 'precio'));
      t += monto;
      var lista = row.getAttribute('data-origen');
      if (lista) { porLista[lista] = (porLista[lista] || 0) + monto; }
      row.classList.toggle('fi-edit__row--out', num(campo(row, 'cantidad')) === 0);
      var btn = row.querySelector('[data-fi-sacar]');
      if (btn) { btn.textContent = num(campo(row, 'cantidad')) === 0 && campo(row, 'line_id').value ? 'Dejar' : 'Sacar'; }
    });
    Array.prototype.forEach.call(filas.querySelectorAll('[data-fi-subtotal]'), function (el) {
      el.textContent = plata(redondo(porLista[el.getAttribute('data-fi-subtotal')] || 0));
    });
    return redondo(t);
  }
  function pintar() {
    var t = suma();
    total.textContent = plata(t);
    if (!cobrado) { return; }
    if (sigue.value === '1') { cobrado.value = String(t); }
    var resto = redondo(t - num(cobrado));
    saldo.textContent = !resto ? '' : resto > 0
      ? 'El cliente queda debiendo ' + plata(resto) + ' de esta venta.'
      : 'Quedan ' + plata(-resto) + ' a favor del cliente.';
  }

  function sacar(row) {
    if (!campo(row, 'line_id').value) { row.parentNode.removeChild(row); return; }
    var q = campo(row, 'cantidad');
    q.value = num(q) === 0 ? '1' : '0';
  }
  function preparar(row) {
    var btn = row.querySelector('[data-fi-sacar]');
    if (btn) { btn.hidden = false; }
  }

  function oculto(name, value) {
    var i = document.createElement('input');
    i.type = 'hidden'; i.name = name; i.value = value;
    return i;
  }
  function numero(name, label, value) {
    var l = document.createElement('label');
    l.className = 'fi-edit__f';
    var s = document.createElement('span');
    s.textContent = label;
    var i = document.createElement('input');
    i.className = 'dn-input dn-num'; i.name = name; i.type = 'number'; i.min = '0'; i.step = 'any';
    i.required = true; i.setAttribute('inputmode', 'decimal'); i.value = String(value);
    l.appendChild(s); l.appendChild(i);
    return l;
  }
  function agregar(p) {
    var row = document.createElement('li');
    row.className = 'fi-edit__row';
    row.setAttribute('data-fi-row', '');
    row.appendChild(oculto('line_id', ''));
    row.appendChild(oculto('product_id', p.id));
    var b = document.createElement('b');
    b.className = 'fi-edit__name';
    b.textContent = p.nombre;
    row.appendChild(b);
    row.appendChild(numero('cantidad', 'Cantidad', 1));
    row.appendChild(numero('precio', 'Precio', p.precio));
    // 19.0.1.129.102: before the voucher a seller never types a price
    if (form.getAttribute('data-sin-precios') === '1') { campo(row, 'precio').readOnly = true; }
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'dn-btn dn-btn--ghost dn-btn--sm dn-btn--auto';
    btn.setAttribute('data-fi-sacar', '');
    btn.textContent = 'Sacar';
    row.appendChild(btn);
    filas.appendChild(row);
    encontrados.textContent = '';
    buscar.value = '';
    pintar();
    campo(row, 'cantidad').select();
  }

  var espera = null, pedido = 0;
  function buscarProductos() {
    var q = buscar.value.replace(/\s+/g, ' ').trim();
    var mio = ++pedido;
    if (q.length < 2) { encontrados.textContent = ''; return; }
    fetch(form.getAttribute('data-productos') + '?q=' + encodeURIComponent(q), {credentials: 'same-origin'})
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (mio !== pedido) { return; }  // an older answer that arrives late
        encontrados.textContent = '';
        (data.productos || []).forEach(function (p) {
          var li = document.createElement('li');
          var btn = document.createElement('button');
          btn.type = 'button';
          var n = document.createElement('span');
          n.textContent = p.nombre;
          var pr = document.createElement('b');
          pr.className = 'dn-num';
          pr.textContent = plata(p.precio);
          btn.appendChild(n); btn.appendChild(pr);
          btn.addEventListener('click', function () { agregar(p); });
          li.appendChild(btn);
          encontrados.appendChild(li);
        });
        if (!encontrados.children.length) {
          var li = document.createElement('li');
          li.className = 'dp-meta';
          li.textContent = 'No hay productos a la venta con ese nombre.';
          encontrados.appendChild(li);
        }
      })
      .catch(function () { /* offline: the search just shows nothing */ });
  }

  // 19.0.1.129.87: another customer
  var clienteQ = document.getElementById('fi-cliente-q');
  var clientes = document.getElementById('fi-clientes');
  var esperaCliente = null, pedidoCliente = 0;
  function elegirCliente(c) {
    document.getElementById('fi-cliente').value = c.id;
    clientes.textContent = '';
    form.submit();
  }
  function buscarClientes() {
    var q = clienteQ.value.replace(/\s+/g, ' ').trim();
    var mio = ++pedidoCliente;
    if (q.length < 3) { clientes.textContent = ''; return; }
    fetch(form.getAttribute('data-clientes') + '?q=' + encodeURIComponent(q), {credentials: 'same-origin'})
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (mio !== pedidoCliente) { return; }
        clientes.textContent = '';
        (data.clientes || []).forEach(function (c) {
          var li = document.createElement('li');
          var btn = document.createElement('button');
          btn.type = 'button';
          var n = document.createElement('span');
          n.textContent = c.nombre;
          var d = document.createElement('span');
          d.className = 'dp-meta';
          d.textContent = [c.domicilio, c.ciudad].filter(Boolean).join(' · ');
          btn.appendChild(n); btn.appendChild(d);
          btn.addEventListener('click', function () { elegirCliente(c); });
          li.appendChild(btn);
          clientes.appendChild(li);
        });
        if (!clientes.children.length) {
          var li = document.createElement('li');
          li.className = 'dp-meta';
          li.textContent = 'No hay otro cliente con ese nombre.';
          clientes.appendChild(li);
        }
      })
      .catch(function () { /* offline: the search just shows nothing */ });
  }
  if (clienteQ) {
    clienteQ.hidden = false;
    clienteQ.addEventListener('input', function () {
      clearTimeout(esperaCliente);
      esperaCliente = setTimeout(buscarClientes, DELAY);
    });
    clienteQ.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); } });
  }

  Array.prototype.forEach.call(lasFilas(), preparar);
  document.getElementById('fi-agregar').hidden = false;
  filas.addEventListener('click', function (ev) {
    var btn = ev.target.closest ? ev.target.closest('[data-fi-sacar]') : null;
    if (btn) { sacar(btn.parentNode); pintar(); }
  });
  filas.addEventListener('input', pintar);
  if (cobrado) {
    cobrado.addEventListener('input', function () {
      // typed by hand: from there on it is what the user says
      if (redondo(num(cobrado)) !== suma()) { sigue.value = '0'; }
      pintar();
    });
  }
  buscar.addEventListener('input', function () {
    clearTimeout(espera);
    espera = setTimeout(buscarProductos, DELAY);
  });
  buscar.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); } });
  var enviando = false;
  form.addEventListener('submit', function (ev) {
    if (enviando) { ev.preventDefault(); return; }
    enviando = true;
  });
  pintar();
})();
