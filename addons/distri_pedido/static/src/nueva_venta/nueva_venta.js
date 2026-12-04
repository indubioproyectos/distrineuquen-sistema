/* «Nueva venta» (19.0.1.129.30, controllers/nueva_venta.py): the customer
 * (/pedido/clientes), the cart priced with his list (/nueva-venta/catalogo),
 * «Pegar mensaje de AgilPedido» (/nueva-venta/pegar) and the exit. The form
 * posts by fetch (DN.api) and goes where the answer says.
 *
 * 19.0.1.129.35: once the customer is picked, «Repetir» one of his last
 * orders, his account, «¿Cuál es el WhatsApp del cliente?» when he has none,
 * «Nombre y apellido» and «Registrar la ubicación (GPS)» (#56), «Va por
 * encomienda», and the draft kept on the phone (#59): customer, cart, exit
 * and answers go to localStorage on every change and are offered back
 * («Seguir» / «Descartar») until the sale is loaded.
 *
 * 19.0.1.129.40 («más rápida»): picking a customer is enough (his data are
 * in «Datos del cliente», a sheet, and «Ver ficha»; «+ Nuevo cliente» next to
 * the search); the WhatsApp question only at an exit that confirms;
 * «Elegir productos» opens /pedido's catalog on the whole screen
 * (/nueva-venta/productos, nueva_venta_productos.js), which writes the cart
 * into the draft and comes back here (?volver=1): the draft is then taken
 * up without asking, at the exit step. Tapping a product found in the
 * search adds it (or finds its line) and puts the cursor in its quantity.
 *
 * 19.0.1.129.42: the customer list shows only from the 2nd letter typed
 * (not on open, not on «Cambiar»); before that, a one-line hint.
 *
 * 19.0.1.129.59 (administración only, body data-precios="1"; the server
 * checks it again): each cart line has its unit price to change (the
 * customer's list price by default) and «Producto nuevo» creates a product
 * (/nueva-venta/producto) and puts it in the cart at its price. A changed
 * price goes with its line as `precio`; both are kept in the draft.
 *
 * 19.0.1.129.102 («como Odoo»): the sale being typed is a draft on the
 * server («Borrador», controllers/borrador_venta.py), saved a moment after
 * every change (borrador_venta.js; the header says «Guardado 10:14»).
 * localStorage stays as the copy of the sale open on this phone and the
 * buffer of what could not be sent. «Nueva» leaves the sale as «Borrador»
 * and starts another; «Borradores» lists them and ?borrador=<id> takes one
 * up again (from the phone or the PC). The customer card (address, phone /
 * WhatsApp, balance) carries «Punto de venta / Entregar en»: required with
 * two or more shops, preselected with one; the search also finds a
 * customer by the name or the address of a shop. */
(function () {
  'use strict';
  var DN = window.DN;
  var form = DN.$('[data-nv-form]');
  if (!form) { return; }
  var $ = function (id) { return document.getElementById(id); };
  var h = DN.h;
  var productos = [];
  var porId = {};
  var carrito = {};   // template id -> quantity
  var anteriores = [];
  var cliente = null; // {id, nombre}
  var espera = null;
  var KEY = 'dn:nv:borrador:' + (document.body.getAttribute('data-uid') || '0');
  var DIAS_BORRADOR = 7;
  var MAX_PRECISION = 150;  // m, models/datos_entrega.py MAX_ACCURACY_M
  // the answers kept with the draft (never the CSRF token nor `envio`)
  var CAMPOS = ['entrega', 'entrega_id', 'telefono', 'domicilio', 'comentario', 'nota_deposito', 'fecha', 'motivo',
    'contacto', 'wa_area', 'wa_numero', 'enc_nombre', 'enc_dni', 'enc_localidad', 'enc_pago_destino_monto'];
  var restaurando = false;
  var datos = null;   // the picked customer as /nueva-venta/catalogo sent it
  var VOLVER = 'dn:nv:volver';
  // 19.0.1.129.59
  var PRECIOS = document.body.getAttribute('data-precios') === '1';
  var precios = {};   // template id -> typed unit price
  var extras = {};    // template id -> row of a product outside the catalog
  // 19.0.1.129.102: the draft on the server (borrador_venta.js)
  var auto = window.DNBorrador ? window.DNBorrador.crear({
    alCambiar: function (e) {
      var el = $('nv-b-estado');
      el.textContent = e.texto;
      el.className = 'nv-dbar__estado' + (e.clase ? ' nv-dbar__estado--' + e.clase : '');
      $('nv-b-descartar').hidden = !e.srv.id;
      $('nv-borrador-id').value = e.srv.id || '';
    },
    alGuardar: function (r, srv) {
      $('nv-b-n').textContent = r.borradores ? '(' + r.borradores + ')' : '';
      // the copy on the phone knows its draft (a reload goes on with it)
      try {
        var b = JSON.parse(localStorage.getItem(KEY) || 'null');
        if (b) { b.srv = srv; localStorage.setItem(KEY, JSON.stringify(b)); }
      } catch (e) { /* private mode */ }
    },
    alCerrar: function (r) {
      if (r.cerrado) { borrarBorrador(); }
      error(r.error || 'El borrador cambió en otra pantalla.');
    }
  }) : null;

  function plata(n) {
    return window.DNMonto ? window.DNMonto.formato(Math.round(n)) : '$ ' + Math.round(n).toLocaleString('es-AR');
  }

  // 19.0.1.129.59: a typed price (models/nueva_venta.py precio_valido).
  // 19.0.1.129.108 (H-19): the one rule of static/src/kit/montos.js; an
  // ambiguous «25,000» is 0 and its message is the question (precioMalo)
  function leerPrecio(v) {
    var n = typeof v === 'number' ? v : window.DNMonto.valor(v);
    return isFinite(n) && n > 0 && n <= 1e8 ? Math.round(n * 100) / 100 : 0;
  }
  function precioMalo(v, texto) {
    var q = window.DNMonto.pregunta(v);
    return q ? q + ' Escribilo sin la coma de miles, o con coma y centavos.' : texto;
  }
  function precioDe(id) {
    if (precios[id]) { return precios[id]; }
    return (porId[id] && porId[id].precio) || 0;
  }
  function sumarExtras() {
    Object.keys(extras).forEach(function (id) {
      if (!porId[id]) { productos.push(extras[id]); porId[id] = extras[id]; }
    });
  }

  function error(text) {
    var el = $('nv-error');
    el.querySelector('span').textContent = text || '';
    el.hidden = !text;
    if (text) { el.scrollIntoView({block: 'center'}); }
  }

  // ------------------------------------------------------------ draft (#59)

  function leerBorrador() {
    try {
      var b = JSON.parse(localStorage.getItem(KEY) || 'null');
      if (!b || !b.cliente || (Date.now() - (b.t || 0)) > DIAS_BORRADOR * 864e5) { return null; }
      return b;
    } catch (e) { return null; }
  }

  function borrarBorrador() {
    try { localStorage.removeItem(KEY); } catch (e) { /* private mode */ }
  }

  // 19.0.1.129.40: back from the picker or the customer screen
  function marcarVuelta() {
    try { sessionStorage.setItem(VOLVER, '1'); } catch (e) { /* private mode */ }
  }
  function esVuelta() {
    var url = (window.location && window.location.search) || '';
    var flag = false;
    try { flag = sessionStorage.getItem(VOLVER) === '1'; sessionStorage.removeItem(VOLVER); } catch (e) {
      /* private mode */ }
    if (/[?&]volver=/.test(url) && window.history && history.replaceState) {
      try { history.replaceState(history.state, '', window.location.pathname); } catch (e) { /* old */ }
    }
    return flag || /[?&]volver=/.test(url);
  }

  function guardarBorrador() {
    if (restaurando || !cliente) { return; }
    var campos = {};
    CAMPOS.forEach(function (n) { var el = form.elements[n]; if (el) { campos[n] = el.value; } });
    var data = {t: Date.now(), cliente: cliente, carrito: carrito, salida: salida(), campos: campos,
      precios: PRECIOS ? precios : {}, extras: PRECIOS ? extras : {},
      encomienda: $('nv-encomienda').checked, pago_destino: $('nv-pago-destino').checked, sin_wa: !!($('nv-sin-wa') && $('nv-sin-wa').checked),
      lista: paramsLista(), srv: auto ? auto.srv() : null};
    try { localStorage.setItem(KEY, JSON.stringify(data)); } catch (e) { /* full or private */ }
    if (auto) { auto.guardar(paraServidor(data)); }
  }

  // 19.0.1.129.102: the screen as the server keeps it (the PC's shape:
  // `renglones` instead of the phone's cart and prices) and back
  function paraServidor(data) {
    var ids = Object.keys(data.carrito || {}).filter(function (id) { return data.carrito[id] > 0; });
    return {cliente: data.cliente, salida: data.salida, campos: data.campos, extras: data.extras,
      encomienda: data.encomienda, pago_destino: data.pago_destino, sin_wa: data.sin_wa, lista: data.lista,
      renglones: ids.map(function (id) {
        var r = {id: +id, cantidad: data.carrito[id]};
        if (data.precios && data.precios[id]) { r.precio = data.precios[id]; }
        return r;
      })};
  }
  function deServidor(d) {
    var c = {}, p = {};
    (d.renglones || []).forEach(function (r) {
      c[r.id] = r.cantidad;
      if (r.precio) { p[r.id] = r.precio; }
    });
    return {t: Date.now(), cliente: d.cliente, carrito: c, precios: p, salida: d.salida || '',
      campos: d.campos || {}, extras: d.extras || {}, encomienda: !!d.encomienda,
      pago_destino: !!d.pago_destino, sin_wa: !!d.sin_wa, lista: d.lista || '', srv: d.srv || null};
  }

  function ofrecerBorrador() {
    var b = leerBorrador();
    if (!b) { return; }
    if (esVuelta()) {
      // 19.0.1.129.40: coming back from «Elegir productos» or the customer
      // screen: the same sale goes on, nothing to ask
      elegirCliente(b.cliente, b);
      return;
    }
    var n = Object.keys(b.carrito || {}).length;
    $('nv-borrador-txt').textContent = 'Tenés una venta sin terminar: ' + b.cliente.nombre +
      (n ? ', ' + n + (n === 1 ? ' producto' : ' productos') : '') + '.';
    $('nv-borrador').hidden = false;
    // 19.0.1.129.102: a cart kept on this phone before this version becomes
    // a draft on the server now, once
    if (auto && !(b.srv && b.srv.id)) { auto.poner(null); auto.guardar(paraServidor(b)); auto.ahora(); }
    $('nv-borrador-seguir').addEventListener('click', function () {
      $('nv-borrador').hidden = true;
      b = leerBorrador() || b;
      elegirCliente(b.cliente, b);
    });
    // 19.0.1.129.102 «Empezar otra»: the unfinished sale is not lost, it
    // stays in «Borradores» (a cart from before this version is saved
    // there first)
    $('nv-borrador-descartar').addEventListener('click', function () {
      var btn = $('nv-borrador-descartar');
      btn.disabled = true;
      b = leerBorrador() || b;
      dejarComoBorrador(b).then(function (ok) {
        btn.disabled = false;
        if (!ok) { error('No se pudo guardar esa venta como borrador (sin conexión): probá de nuevo o tocá «Seguir».'); return; }
        $('nv-borrador').hidden = true;
        borrarBorrador();
        if (auto) { auto.poner(null); }
        $('nv-q-cliente').focus();
      });
    });
  }

  // the sale kept on this phone is on the server too: true when it is
  function dejarComoBorrador(b) {
    if (!auto || !b || !b.cliente) { return Promise.resolve(true); }
    auto.poner(b.srv || null);
    auto.guardar(paraServidor(b));
    return auto.ahora().then(function (r) { return !!(r && (r.ok || r.cerrado)); });
  }

  function restaurar(b) {
    restaurando = true;
    Object.keys(b.carrito || {}).forEach(function (id) { if (porId[id]) { carrito[id] = b.carrito[id]; } });
    if (PRECIOS) {
      Object.keys(b.precios || {}).forEach(function (id) {
        if (porId[id] && leerPrecio(b.precios[id])) { precios[id] = leerPrecio(b.precios[id]); }
      });
    }
    Object.keys(b.campos || {}).forEach(function (n) {
      var el = form.elements[n];
      if (el && b.campos[n] != null) { el.value = b.campos[n]; }
    });
    if (b.salida) {
      var r = DN.$('input[name=salida][value="' + b.salida + '"]', form);
      if (r) { r.checked = true; }
    }
    $('nv-encomienda').checked = !!b.encomienda;
    $('nv-pago-destino').checked = !!b.pago_destino;
    if ($('nv-sin-wa')) { $('nv-sin-wa').checked = !!b.sin_wa; }
    restaurando = false;
    encomienda();
    pintarCarrito();
    if (b.paso === 'salida' && $('nv-paso-salida').scrollIntoView) {
      $('nv-paso-salida').scrollIntoView({block: 'start'});
    }
  }

  // ------------------------------------------------------------ customer

  // 19.0.1.129.42 (audit 1): no list until the 2nd letter is typed, on open
  // and on «Cambiar»; only the answer to the newest search is drawn
  var MIN_LETRAS = 2;
  var AVISO_BUSCAR = 'Escribí el nombre, el CUIT o el WhatsApp.';
  var ultimaBusqueda = 0;
  function debeBuscar(q) { return String(q || '').trim().length >= MIN_LETRAS; }
  window.DNNuevaVenta = {debeBuscar: debeBuscar, MIN_LETRAS: MIN_LETRAS};

  function buscarClientes() {
    var q = $('nv-q-cliente').value;
    var n = ++ultimaBusqueda;
    if (!debeBuscar(q)) {
      $('nv-clientes').innerHTML = '<p class="nv-meta">' + h(AVISO_BUSCAR) + '</p>';
      return;
    }
    DN.api('/pedido/clientes?locales=1&q=' + encodeURIComponent(q.trim())).then(function (filas) {
      if (n !== ultimaBusqueda) { return; }
      var box = $('nv-clientes');
      if (!filas.length) { box.innerHTML = '<p class="nv-meta">Ningún cliente coincide.</p>'; return; }
      box.innerHTML = filas.map(function (f, i) {
        return '<button type="button" class="nv-item" data-i="' + i + '"><b>' + h(f.nombre) +
          (f.local ? ' · ' + h(f.local.nombre) : '') + '</b><small>' + h([f.direccion || f.ciudad, f.whatsapp, f.mio ? 'tu cliente' : ''].filter(Boolean).join(' · ')) +
          '</small></button>';
      }).join('');
      DN.$$('button', box).forEach(function (b) {
        b.addEventListener('click', function () {
          var f = filas[+b.dataset.i];
          elegirCliente(f, null, f.local ? f.local.id : null);
        });
      });
    }).catch(DN.fail);
  }

  function elegirCliente(f, borrador, local) {
    error('');
    // 19.0.1.129.102: taking a sale up again goes on with its draft
    // (a first customer picked with nothing taken up starts a new one)
    if (auto && (borrador || !cliente)) { auto.poner((borrador && borrador.srv) || null); }
    var lista = (borrador && borrador.lista) || '';
    DN.api('/nueva-venta/catalogo?cliente_id=' + f.id + lista).then(function (data) {
      var c = data.cliente;
      if (cliente && cliente.id !== c.id) {
        // another customer: his answers are not the previous one's
        ['wa_area', 'wa_numero', 'contacto', 'lat', 'lng', 'precision'].forEach(function (n) {
          if (form.elements[n]) { form.elements[n].value = ''; }
        });
        $('nv-gps-txt').textContent = 'Opcional: tocalo estando en el comercio.';
      }
      cliente = {id: c.id, nombre: c.nombre};
      $('nv-cliente-id').value = c.id;
      pintarCliente(c, local || null);
      $('nv-elegido').hidden = false;
      $('nv-buscar-cliente').hidden = true;
      $('nv-cliente-extra').hidden = false;
      if (c.sin_whatsapp && !$('nv-wa-area').value && !$('nv-wa-numero').value) {
        $('nv-wa-area').value = c.wa_area || '';
        $('nv-wa-numero').value = c.wa_numero || '';
      }
      productos = data.productos;
      porId = {};
      productos.forEach(function (p) { porId[p.id] = p; });
      // 19.0.1.129.59: the products made on the spot stay (any customer)
      if (PRECIOS && borrador && borrador.extras) {
        Object.keys(borrador.extras).forEach(function (id) { extras[id] = borrador.extras[id]; });
      }
      if (PRECIOS) { sumarExtras(); }
      // what is not in this customer's catalog leaves the cart
      Object.keys(carrito).forEach(function (id) { if (!porId[id]) { delete carrito[id]; } });
      pintarAnteriores(data.anteriores || []);
      pintarListaVenta(data.lista_venta, lista);
      $('nv-paso-carrito').hidden = false;
      $('nv-paso-salida').hidden = false;
      if (borrador) { restaurar(borrador); }
      pintarProductos();
      pintarCarrito();
    }).catch(function (e) { error(e.message); });
  }

  // 19.0.1.129.102: «Punto de venta / Entregar en» (models/punto_venta.py):
  // the customer's shops; with two or more nothing is preselected and one
  // has to be chosen; with one point only its text shows. `elegido`: the
  // point to select now (a shop found by the search).
  function pintarPuntos(PFX, c, elegido) {
    var box = $(PFX + '-entrega-local'), sel = $(PFX + '-entrega-id');
    if (!box || !sel) { return; }
    var pv = c.puntos || {puntos: [], elegido: '', requerido: false};
    var ids = pv.puntos.map(function (p) { return String(p.id); });
    // `elegido`: an id selects it, null starts without a choice (a customer
    // just picked), undefined keeps what was chosen (the same customer again)
    var antes = elegido ? String(elegido) : (elegido === null ? '' : sel.value);
    sel.innerHTML = '';
    if (pv.requerido) {
      var vacio = document.createElement('option');
      vacio.value = '';
      vacio.textContent = 'Elegí el punto de venta';
      sel.appendChild(vacio);
    }
    pv.puntos.forEach(function (p) {
      var o = document.createElement('option');
      o.value = String(p.id);
      o.textContent = p.nombre + (p.domicilio ? ' · ' + p.domicilio : '');
      o.setAttribute('data-domicilio', p.domicilio || '');
      sel.appendChild(o);
    });
    sel.value = ids.indexOf(antes) !== -1 ? antes : (pv.elegido ? String(pv.elegido) : '');
    sel.dataset.requerido = pv.requerido ? '1' : '0';
    box.hidden = pv.puntos.length < 2;
    var uno = pv.puntos.length === 1 ? pv.puntos[0] : null;
    $(PFX + '-punto-txt').textContent = uno && !uno.propio
      ? 'Entregar en: ' + uno.nombre + (uno.domicilio ? ' · ' + uno.domicilio : '') : '';
    var domicilio = function () {
      var o = sel.options && sel.options[sel.selectedIndex];
      if (sel.value && o) { $(PFX + '-domicilio').value = o.getAttribute('data-domicilio') || c.domicilio || ''; }
      $(PFX + '-punto-err').hidden = true;
      pintarUbicacion(PFX, c, pv, sel.value);
    };
    domicilio();
    sel.onchange = domicilio;
  }
  // 19.0.1.129.105: «Ubicación confirmada · Ver en el mapa · Cómo llegar»
  // of the point of sale chosen (the customer's own without a choice)
  function pintarUbicacion(PFX, c, pv, elegido) {
    var punto = (pv.puntos || []).filter(function (p) { return String(p.id) === String(elegido || ''); })[0];
    if (DN.ubicacion) { DN.ubicacion($(PFX + '-ubicacion'), (punto && punto.ubicacion) || c.ubicacion || null); }
  }
  function faltaPunto(PFX) {
    var sel = $(PFX + '-entrega-id');
    return !!sel && !!sel.dataset && sel.dataset.requerido === '1' && !sel.value;
  }

  // what the screen shows of him (also after «Datos del cliente»)
  function pintarCliente(c, local) {
    datos = c;
    $('nv-cliente-nombre').textContent = c.nombre;
    // 19.0.1.129.102: the card carries his address and phone
    $('nv-cliente-meta').textContent = '';
    $('nv-card').hidden = false;
    $('nv-card-dir').textContent = c.domicilio || 'Sin domicilio cargado';
    $('nv-card-tel').textContent = [c.telefono && c.telefono !== c.whatsapp ? 'Tel. ' + c.telefono : '',
      c.whatsapp ? 'WhatsApp ' + c.whatsapp : 'Sin WhatsApp'].filter(Boolean).join(' · ');
    $('nv-card-wa').hidden = !c.wa_url;
    if (c.wa_url) { $('nv-card-wa').href = c.wa_url; }
    pintarSaldo(c);
    $('nv-lista').textContent = c.lista ? '· precios de ' + c.lista : '';
    $('nv-telefono').value = c.whatsapp || '';
    $('nv-domicilio').value = c.domicilio || '';
    pintarPuntos('nv', c, local);
    $('nv-entrega-resumen').textContent = [c.domicilio, c.whatsapp].filter(Boolean).join(' · ') ||
      '(su ficha no tiene domicilio ni teléfono)';
    $('nv-cuenta').hidden = !c.cuenta;
    if (c.cuenta) { $('nv-cuenta').href = c.cuenta; }
    // 19.0.1.129.80: the «sirena roja» under his name
    if (DN.deuda) { DN.deuda($('nv-deuda'), c.deuda); }
    $('nv-cliente-acc').hidden = false;
    $('nv-ficha').hidden = !c.ficha;
    if (c.ficha) { $('nv-ficha').href = c.ficha; }
    $('nv-elegir').href = '/nueva-venta/productos?cliente_id=' + encodeURIComponent(c.id) + paramsLista();
    listo();
  }

  // 19.0.1.129.102: his balance as a chip, when the accounts app shows him
  // to this user and the debt alert does not already say it
  function pintarSaldo(c) {
    var chip = $('nv-saldo');
    var ver = c.saldo != null && !c.deuda;
    chip.hidden = !ver;
    if (!ver) { return; }
    chip.textContent = c.saldo > 0.005 ? 'Debe ' + c.saldo_texto : (c.saldo < -0.005 ? 'A favor ' + c.saldo_texto : 'Al día');
    chip.className = 'dn-chip ' + (c.saldo > 0.005 ? 'dn-chip--warn' : 'dn-chip--ok');
  }

  // 19.0.1.129.69 (administración only): the list of this sale, the
  // settings of «Listas y accesos»; the server checks who may again
  function paramsLista() {
    var box = $('nv-lista-venta');
    // 19.0.1.129.70: «Categoría» first; Cigarrillos / May general only for
    // «Mayorista»; empty = the customer's own list
    if (!box || box.hidden || !$('nv-lv-tipo').value) { return ''; }
    var tipo = $('nv-lv-tipo').value;
    // 19.0.1.129.72: «Precio especial», with any Categoría
    var esp = $('nv-lv-esp').checked ? '&lista_esp=1' : '';
    if (tipo !== 'mayorista') { return '&lista_tipo=' + encodeURIComponent(tipo) + esp; }
    if (!$('nv-lv-cig').value) { return ''; }
    return '&lista_tipo=mayorista&lista_cig=' + encodeURIComponent($('nv-lv-cig').value) +
      '&lista_mg=' + encodeURIComponent($('nv-lv-mg').value) + esp;
  }
  function mostrarMayorista() {
    var may = $('nv-lv-tipo').value === 'mayorista';
    $('nv-lv-may').hidden = !may;
    // disabled: not posted with the sale
    $('nv-lv-cig').disabled = !may;
    $('nv-lv-mg').disabled = !may;
    // «La de su ficha»: the checkbox goes with it (not posted)
    $('nv-lv-esp').disabled = !$('nv-lv-tipo').value;
  }
  function pintarListaVenta(lv, elegida) {
    var box = $('nv-lista-venta');
    if (!box) { return; }
    box.hidden = !lv;
    if (!lv) { return; }
    var tipo = $('nv-lv-tipo'), cig = $('nv-lv-cig');
    $('nv-lv-asignada').textContent = 'Lista asignada: ' + (lv.asignada || lv.lista);
    var opciones = function (lista) {
      return lista.map(function (o) {
        return '<option value="' + h(o.valor) + '">' + h(o.nombre) + '</option>';
      }).join('');
    };
    tipo.innerHTML = (lv.tipo ? '' : '<option value="">La de su ficha (' + h(lv.lista) + ')</option>') +
      opciones(lv.tipos);
    tipo.value = lv.tipo || '';
    cig.innerHTML = opciones(lv.opciones);
    cig.value = lv.cig || 'ninguno';
    $('nv-lv-mg').value = lv.mg ? '1' : '0';
    $('nv-lv-esp').checked = !!lv.esp;
    // the draft's choice (coming back from «Elegir productos»); a draft of
    // 129.69 has no lista_tipo: its Cigarrillos meant «Mayorista»
    var t = /lista_tipo=([^&]*)/.exec(elegida || '');
    var c = /lista_cig=([^&]*)/.exec(elegida || ''), m = /lista_mg=([^&]*)/.exec(elegida || '');
    // 129.70's «Especial» Categoría: General + Precio especial (129.72)
    if (t && decodeURIComponent(t[1]) === 'especial') {
      tipo.value = 'general';
      $('nv-lv-esp').checked = true;
    } else if (t && tipo.querySelector('option[value="' + decodeURIComponent(t[1]) + '"]')) {
      tipo.value = decodeURIComponent(t[1]);
      if (t[1]) { $('nv-lv-esp').checked = /lista_esp=1/.test(elegida); }
    } else if (!t && c) {
      tipo.value = 'mayorista';
    }
    if (c && cig.querySelector('option[value="' + decodeURIComponent(c[1]) + '"]')) {
      cig.value = decodeURIComponent(c[1]);
      $('nv-lv-mg').value = m && m[1] === '1' ? '1' : '0';
    }
    mostrarMayorista();
    if (cliente) {
      $('nv-elegir').href = '/nueva-venta/productos?cliente_id=' + encodeURIComponent(cliente.id) +
        paramsLista();
    }
  }
  function cambiarListaVenta() {
    if (!cliente) { return; }
    mostrarMayorista();
    DN.api('/nueva-venta/catalogo?cliente_id=' + cliente.id + paramsLista()).then(function (data) {
      productos = data.productos;
      porId = {};
      productos.forEach(function (p) { porId[p.id] = p; });
      if (PRECIOS) { sumarExtras(); }
      Object.keys(carrito).forEach(function (id) { if (!porId[id]) { delete carrito[id]; } });
      $('nv-lista').textContent = data.cliente.lista ? '· precios de ' + data.cliente.lista : '';
      $('nv-elegir').href = '/nueva-venta/productos?cliente_id=' + encodeURIComponent(cliente.id) +
        paramsLista();
      pintarProductos();
      pintarCarrito();
      guardarBorrador();
    }).catch(function (e) { error(e.message); });
  }
  if ($('nv-lista-venta')) {
    $('nv-lv-tipo').addEventListener('change', cambiarListaVenta);
    $('nv-lv-cig').addEventListener('change', cambiarListaVenta);
    $('nv-lv-mg').addEventListener('change', cambiarListaVenta);
    $('nv-lv-esp').addEventListener('change', cambiarListaVenta);
  }

  // #59 «Repetir»: the lines of one of his last orders replace the cart
  function pintarAnteriores(lista) {
    anteriores = lista;
    // 19.0.1.129.79 (owner): not offered any more, the step was too long
    $('nv-anteriores-box').hidden = true;
    $('nv-anteriores').innerHTML = lista.map(function (a, i) {
      return '<div class="nv-item nv-anterior"><span><b>' + h(a.nombre) + '</b><small>' +
        h([a.fecha, a.total, a.renglones.length + (a.renglones.length === 1 ? ' producto' : ' productos')]
          .join(' · ')) + (a.fuera ? h(' · ' + a.fuera + ' ya no se pueden repetir') : '') +
        '</small></span><button type="button" class="dn-btn dn-btn--outline dn-btn--sm" data-rep="' + i +
        '">Repetir</button></div>';
    }).join('');
  }
  $('nv-anteriores').addEventListener('click', function (ev) {
    var b = ev.target.closest('button[data-rep]');
    if (!b) { return; }
    var a = anteriores[+b.dataset.rep];
    carrito = {};
    a.renglones.forEach(function (r) { if (porId[r.id]) { carrito[r.id] = r.cantidad; } });
    pintarCarrito();
    pintarProductos();
    DN.toast('Se cargó ' + a.nombre + ': revisá las cantidades.', 'ok');
  });

  // #56: the phone's GPS at the shop
  $('nv-gps').addEventListener('click', function () {
    var txt = $('nv-gps-txt');
    if (!navigator.geolocation) { txt.textContent = 'Este celular no da la ubicación.'; return; }
    txt.textContent = 'Buscando la ubicación…';
    navigator.geolocation.getCurrentPosition(function (pos) {
      var c = pos.coords;
      if (c.accuracy > MAX_PRECISION) {
        txt.textContent = 'La ubicación no es precisa (±' + Math.round(c.accuracy) +
          ' m): salí a la vereda o prendé el GPS y probá de nuevo.';
        return;
      }
      $('nv-lat').value = c.latitude;
      $('nv-lng').value = c.longitude;
      $('nv-precision').value = c.accuracy;
      txt.textContent = 'Ubicación registrada (±' + Math.round(c.accuracy) + ' m). Se guarda con la venta.';
    }, function () {
      txt.textContent = 'No se pudo leer la ubicación: revisá el permiso del GPS.';
    }, {enableHighAccuracy: true, timeout: 20000, maximumAge: 0});
  });

  // ------------------------------------------------------------ cart

  // 19.0.1.129.59: the unit price of a cart line, to change (administración)
  function campoPrecio(p) {
    var cambiado = !!precios[p.id] && !p.extra;
    return '<label class="nv-precio' + (cambiado ? ' nv-precio--cambiado' : '') + '">' +
      '<span>Precio unitario $</span><input class="dn-input dn-num" data-precio="' + p.id +
      '" inputmode="decimal" enterkeyhint="done" autocomplete="off" aria-label="Precio unitario de ' + h(p.nombre) +
      '" value="' + (precioDe(p.id) ? String(precioDe(p.id)).replace('.', ',') : '') + '"/>' +
      (cambiado ? '<small>Lista: ' + (p.precio_texto ? '$ ' + h(p.precio_texto) : 'sin precio') + '</small>' : '') +
      '</label>';
  }

  function fila(p, enCarrito) {
    var n = carrito[p.id] || 0;
    var editable = PRECIOS && enCarrito;
    return '<div class="nv-prod' + (n ? ' on' : '') + (editable ? ' nv-prod--precio' : '') + '" data-id="' + p.id + '">' +
      '<span class="nv-prod__txt"' + (enCarrito ? '' : ' data-elige="1" role="button" tabindex="0"') +
      '><b>' + h(p.nombre) + '</b><small>' +
      h([p.unidad + (p.contiene ? ' x ' + p.contiene : ''),
         p.precio_texto ? '$ ' + p.precio_texto : 'precio a confirmar'].join(' · ')) +
      (enCarrito ? '' : (p.seccion ? ' · ' + h(p.seccion) : '')) + '</small></span>' +
      '<span class="nv-qty">' +
      '<button type="button" class="dn-icon-btn" data-d="-1" aria-label="Uno menos">−</button>' +
      '<input class="dn-input dn-num" inputmode="numeric" enterkeyhint="done" aria-label="Cantidad" value="' +
      (n || '') + '"/>' +
      '<button type="button" class="dn-icon-btn" data-d="1" aria-label="Uno más">+</button></span>' +
      (editable ? campoPrecio(p) : '') + '</div>';
  }

  function pintarProductos() {
    var q = $('nv-q-prod').value.trim().toLowerCase();
    var box = $('nv-productos');
    if (!q) { box.innerHTML = ''; return; }
    var vistos = productos.filter(function (p) {
      return (p.nombre + ' ' + p.seccion).toLowerCase().indexOf(q) !== -1;
    }).slice(0, 40);
    box.innerHTML = vistos.length ? vistos.map(function (p) { return fila(p, false); }).join('')
      : '<p class="nv-meta">Ningún producto coincide.</p>';
  }

  // 19.0.1.129.71: the cart grouped by the price list of each price, with a
  // subtotal each, when it mixes lists. /nueva-venta/catalogo sends `origen`
  // only to gerencia, administración and sistemas: nobody else gets headings.
  // A product made on the spot has none: General, as the sale will price it.
  var LISTAS = [['distribuidora', 'Lista distribuidora'], ['especial', 'Lista especial'],
    ['general', 'Lista general']];
  function gruposDe(ids) {
    if (!ids.some(function (id) { return porId[id].origen; })) { return null; }
    var grupos = LISTAS.map(function (l) {
      var suyos = ids.filter(function (id) { return (porId[id].origen || 'general') === l[0]; });
      var total = 0;
      suyos.forEach(function (id) { total += carrito[id] * precioDe(id); });
      return {titulo: l[1], ids: suyos, total: total};
    }).filter(function (g) { return g.ids.length; });
    return grupos.length > 1 ? grupos : null;
  }

  function pintarCarrito() {
    var ids = Object.keys(carrito).filter(function (id) { return carrito[id] > 0 && porId[id]; });
    var filas = function (lista) { return lista.map(function (id) { return fila(porId[id], true); }).join(''); };
    var grupos = gruposDe(ids);
    $('nv-carrito').innerHTML = grupos ? grupos.map(function (g) {
      return '<div class="nv-grupo"><b>' + h(g.titulo) + '</b><span class="dn-num">' + plata(g.total) +
        '</span></div>' + filas(g.ids);
    }).join('') : filas(ids);
    $('nv-carrito-vacio').hidden = ids.length > 0;
    var total = 0;
    var unidades = 0;
    ids.forEach(function (id) { total += carrito[id] * precioDe(id); unidades += carrito[id]; });
    $('nv-total').textContent = plata(total);
    $('nv-conteo').textContent = ids.length ? ids.length + (ids.length === 1 ? ' producto' : ' productos') +
      ', ' + unidades + (unidades === 1 ? ' unidad' : ' unidades') : '';
    $('nv-renglones').value = JSON.stringify(ids.map(function (id) {
      var r = {id: +id, cantidad: carrito[id]};
      if (PRECIOS && precios[id]) { r.precio = precios[id]; }
      return r;
    }));
    listo();
  }

  function cambiar(id, valor) {
    var n = Math.max(0, Math.min(10000, Math.floor(+valor || 0)));
    if (n) { carrito[id] = n; } else { delete carrito[id]; if (porId[id] && !porId[id].extra) { delete precios[id]; } }
    pintarCarrito();
    pintarProductos();
  }

  function enLista(ev) {
    var row = ev.target.closest('.nv-prod');
    if (!row) { return; }
    var id = row.dataset.id;
    var btn = ev.target.closest('button[data-d]');
    if (btn && ev.type === 'click') { cambiar(id, (carrito[id] || 0) + (+btn.dataset.d)); }
    if (!btn && ev.type === 'click' && ev.target.closest('[data-elige]')) { elegirProducto(id); }
    if (ev.type === 'change' && ev.target.hasAttribute('data-precio')) { cambiarPrecio(id, ev.target.value); return; }
    if (ev.type === 'change' && ev.target.tagName === 'INPUT') { cambiar(id, ev.target.value); }
  }
  // 19.0.1.129.59: the list price again = no change; empty = the list's
  function cambiarPrecio(id, valor) {
    var p = porId[id];
    if (!PRECIOS || !p) { return; }
    var n = leerPrecio(valor);
    error(String(valor).trim() && !n ? precioMalo(valor, 'El precio de ' + p.nombre + ' tiene que ser un número mayor que cero.') : '');
    if (p.extra) {
      if (n) { precios[id] = n; }
    } else if (n && Math.abs(n - (p.precio || 0)) >= 0.005) {
      precios[id] = n;
    } else {
      delete precios[id];
    }
    pintarCarrito();
  }

  // 19.0.1.129.40: a product found in the search: in the cart once (the
  // same product again finds its line), the search cleared and the cursor
  // in its quantity, ready to type it
  function elegirProducto(id) {
    if (!porId[id]) { return; }
    if (!carrito[id]) { carrito[id] = 1; }
    $('nv-q-prod').value = '';
    pintarCarrito();
    pintarProductos();
    var row = DN.$('#nv-carrito .nv-prod[data-id="' + id + '"] input');
    if (row) {
      row.focus();
      if (row.select) { row.select(); }
    }
  }
  ['nv-productos', 'nv-carrito'].forEach(function (id) {
    $(id).addEventListener('click', enLista);
    $(id).addEventListener('change', enLista);
  });

  // ------------------------------------------------------------ exit

  function salida() {
    var r = DN.$('input[name=salida]:checked', form);
    return r ? r.value : '';
  }

  function listo() {
    var s = salida();
    DN.$$('[data-nv-para]', form).forEach(function (el) {
      el.hidden = el.dataset.nvPara.split(' ').indexOf(s) === -1;
    });
    // 19.0.1.129.40: «¿Cuál es el WhatsApp?» only at an exit that confirms
    $('nv-wa').hidden = !(datos && datos.sin_whatsapp && s && s !== 'presupuesto');
    var hay = $('nv-renglones').value !== '[]';
    $('nv-ok').disabled = !(s && hay && $('nv-cliente-id').value);
    $('nv-ok').textContent = {
      armar: 'Confirmar y mandar a Armado', mostrador: 'Vender en el mostrador',
      entregado: 'Cargar como entregada', presupuesto: 'Guardar el presupuesto'
    }[s] || 'Cargar la venta';
    encomienda();
    guardarBorrador();
  }
  DN.$$('input[name=salida]', form).forEach(function (r) { r.addEventListener('change', listo); });
  form.addEventListener('input', guardarBorrador);
  form.addEventListener('change', guardarBorrador);

  function encomienda() {
    var on = $('nv-encomienda').checked;
    var cuenta = on && (salida() === 'armar' || salida() === 'presupuesto');
    $('nv-enc').hidden = !on;
    // 19.0.1.129.73: «Pago en destino» and its amount
    $('nv-pago-destino-box').hidden = !(on && $('nv-pago-destino').checked);
    ['nv-enc-nombre', 'nv-enc-dni', 'nv-enc-localidad'].forEach(function (id) { $(id).required = cuenta; });
  }
  $('nv-encomienda').addEventListener('change', encomienda);
  $('nv-pago-destino').addEventListener('change', encomienda);

  var hoy = new Date();
  var iso = hoy.getFullYear() + '-' + String(hoy.getMonth() + 1).padStart(2, '0') + '-' +
    String(hoy.getDate()).padStart(2, '0');
  $('nv-fecha').value = iso;
  $('nv-fecha').max = iso;

  // 19.0.1.129.40: needed only while distri_pedido.pedido_requiere_whatsapp is on
  function faltaWhatsapp() {
    if ($('nv-wa').hidden || salida() === 'presupuesto') { return false; }
    if (document.body.getAttribute('data-wa-requerido') !== '1') { return false; }
    return !($('nv-wa-area').value.trim() || $('nv-wa-numero').value.trim());
  }

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    error('');
    if (salida() === 'entregado' && !$('nv-motivo').value.trim()) {
      error('Poné el motivo de la entrega fuera del sistema.');
      return;
    }
    if (faltaWhatsapp()) {
      error('El cliente no tiene WhatsApp y hace falta para confirmar: poné el código de área y el número.');
      $('nv-wa-area').focus();
      return;
    }
    // 19.0.1.129.102: with two or more shops the point of sale is required
    if (faltaPunto('nv')) {
      $('nv-punto-err').hidden = false;
      error('Elegí el punto de venta del cliente (arriba, debajo de su nombre).');
      $('nv-entrega-id').focus();
      return;
    }
    if (form.checkValidity && !form.checkValidity()) { form.reportValidity(); return; }
    var ok = $('nv-ok');
    if (ok.disabled) { return; }
    ok.disabled = true;
    // the autosave stops and the draft itself goes on as the sale
    (auto ? auto.pausar() : Promise.resolve({id: 0})).then(function (srv) {
      $('nv-borrador-id').value = (srv && srv.id) || '';
      return DN.api('/nueva-venta/crear', {body: new FormData(form), timeout: 60000});
    }).then(function (r) {
      if (auto) { auto.soltar(); }
      borrarBorrador();
      window.location.assign(r.url);
    }).catch(function (e) {
      // 19.0.1.129.108 (H-20): no answer is not «no se guardó»
      if (e && e.status === 0 && form.elements.envio && form.elements.envio.value) {
        return verificar(form.elements.envio.value, 0);
      }
      ok.disabled = false;
      error(e.message);
    });
  });

  // 19.0.1.129.108 (H-20): /nueva-venta/verificar by the page's token
  // (`envio`): saved = go to it; not saved = the same page posts the same
  // token again, so a second tap cannot make two sales
  function verificar(envio, n) {
    var ok = $('nv-ok');
    error('No sabemos si se guardó. Verificando…');
    var url = '/nueva-venta/verificar?envio=' + encodeURIComponent(envio) +
      '&salida=' + encodeURIComponent((form.elements.salida && form.elements.salida.value) || '');
    return new Promise(function (r) { setTimeout(r, n ? 3000 : 1000); }).then(function () {
      return DN.api(url, {timeout: 15000});
    }).then(function (r) {
      if (r && r.guardada) {
        if (auto) { auto.soltar(); }
        borrarBorrador();
        window.location.assign(r.url);
        return;
      }
      if (n < 2) { return verificar(envio, n + 1); }
      ok.disabled = false;
      error('No se guardó. Tocá el botón de nuevo: se manda la misma venta, sin duplicarla.');
    }, function (e) {
      if (e && e.status === 0 && n < 2) { return verificar(envio, n + 1); }
      ok.disabled = false;
      error('No sabemos si se guardó (no hay conexión). Cuando vuelva, tocá el botón de nuevo: ' +
            'si ya se había guardado se abre esa misma venta, no se duplica.');
    });
  }

  // ------------------------------------------------------------ the draft bar (129.102)

  // «Nueva»: what is on the screen stays as «Borrador» and an empty sale opens
  $('nv-b-nueva').addEventListener('click', function () {
    var btn = $('nv-b-nueva');
    var b = leerBorrador();
    if (!cliente || !b) { borrarBorrador(); window.location.assign('/nueva-venta?nueva=1'); return; }
    btn.disabled = true;
    guardarBorrador();
    (auto ? auto.ahora() : Promise.resolve({ok: true})).then(function (r) {
      btn.disabled = false;
      if (auto && !(r && (r.ok || r.cerrado))) {
        error('No se pudo guardar el borrador (sin conexión). Esperá a que vuelva la señal y tocá «Nueva» otra vez.');
        return;
      }
      if (auto) { auto.soltar(); }
      borrarBorrador();
      window.location.assign('/nueva-venta?nueva=1');
    });
  });
  $('nv-b-descartar').addEventListener('click', function () {
    var srv = auto && auto.srv();
    if (!srv || !srv.id) { return; }
    DN.confirm('¿Descartar el borrador ' + srv.nombre + '? No se puede deshacer.', 'Sí, descartar').then(function (si) {
      if (!si) { return; }
      auto.pausar().then(function (s) {
        return DN.api('/nueva-venta/borrador/' + s.id + '/descartar', {body: {}});
      }).then(function () {
        auto.soltar();
        borrarBorrador();
        window.location.assign('/nueva-venta?nueva=1');
      }).catch(function (e) { error(e.message); });
    });
  });

  // ------------------------------------------------------------ AgilPedido

  var sheet = $('nv-pegar');
  if (sheet) {
    var hoja = DN.sheet(sheet);
    $('nv-pegar-abrir').addEventListener('click', function () {
      $('nv-pegar-aviso').textContent = '';
      hoja.open();
    });
    DN.$$('[data-dn-close]', sheet).forEach(function (b) { b.addEventListener('click', hoja.close); });
    $('nv-pegar-leer').addEventListener('click', function () {
      DN.api('/nueva-venta/pegar', {body: {mensaje: $('nv-mensaje').value}}).then(function (r) {
        var faltan = [];
        r.renglones.forEach(function (x) {
          if (porId[x.id]) { carrito[x.id] = (carrito[x.id] || 0) + x.cantidad; } else { faltan.push(x.id); }
        });
        pintarCarrito();
        var avisos = r.sin_identificar.slice();
        if (faltan.length) { avisos.push(faltan.length + ' fuera del catálogo de este cliente'); }
        if (avisos.length) {
          $('nv-pegar-aviso').textContent = 'Agregalos a mano: ' + avisos.join(', ') + '.';
          DN.toast('Se cargaron ' + (r.renglones.length - faltan.length) + ' productos. Revisá los que faltan.', '');
        } else {
          hoja.close();
          DN.toast('Se cargaron ' + r.renglones.length + ' productos.', 'ok');
        }
      }).catch(function (e) { $('nv-pegar-aviso').textContent = e.message; });
    });
  }

  // ------------------------------------------------------------ «Producto nuevo» (129.59)

  var hojaProducto = PRECIOS && $('nv-producto') && DN.sheet ? DN.sheet($('nv-producto')) : null;
  if (hojaProducto) {
    DN.$$('[data-dn-close]', $('nv-producto')).forEach(function (b) { b.addEventListener('click', hojaProducto.close); });
    $('nv-producto-abrir').addEventListener('click', function () {
      $('nv-p-nombre').value = $('nv-q-prod').value.trim();
      $('nv-p-precio').value = '';
      $('nv-p-cantidad').value = '1';
      $('nv-producto-aviso').textContent = '';
      hojaProducto.open();
    });
    $('nv-producto-crear').addEventListener('click', function () {
      var nombre = $('nv-p-nombre').value.trim();
      var precio = leerPrecio($('nv-p-precio').value);
      var cantidad = Math.max(1, Math.min(10000, Math.floor(+$('nv-p-cantidad').value || 1)));
      if (nombre.length < 2) { $('nv-producto-aviso').textContent = 'Escribí el nombre del producto.'; return; }
      if (!precio) { $('nv-producto-aviso').textContent = precioMalo($('nv-p-precio').value, 'Poné el precio: un número mayor que cero.'); return; }
      var btn = $('nv-producto-crear');
      btn.disabled = true;
      DN.api('/nueva-venta/producto', {body: {nombre: nombre, precio: precio}}).then(function (r) {
        btn.disabled = false;
        var p = r.producto;
        extras[p.id] = p;
        sumarExtras();
        carrito[p.id] = cantidad;
        precios[p.id] = p.precio;
        $('nv-q-prod').value = '';
        hojaProducto.close();
        pintarCarrito();
        pintarProductos();
        DN.toast('Listo: se creó ' + p.nombre + ' y está en la venta.', 'ok');
      }).catch(function (e) {
        btn.disabled = false;
        $('nv-producto-aviso').textContent = e.message;
      });
    });
  }

  // ------------------------------------------------------------ customer data (129.40)

  function hojaDe(id) {
    var el = $(id);
    if (!el || !DN.sheet) { return null; }
    var hoja = DN.sheet(el);
    DN.$$('[data-dn-close]', el).forEach(function (b) { b.addEventListener('click', hoja.close); });
    return hoja;
  }
  var hojaDatos = hojaDe('nv-datos');
  var hojaNuevo = hojaDe('nv-nuevo');

  $('nv-datos-abrir').addEventListener('click', function () {
    if (!datos || !hojaDatos) { return; }
    $('nv-datos-nombre').textContent = datos.nombre;
    $('nv-d-area').value = '';
    $('nv-d-numero').value = '';
    $('nv-d-wa-actual').textContent = datos.whatsapp ? 'WhatsApp actual: ' + datos.whatsapp +
      '. Poné otro solo si cambió.' : 'No tiene WhatsApp cargado.';
    $('nv-d-calle').value = datos.calle || '';
    $('nv-d-ciudad').value = datos.ciudad || '';
    $('nv-datos-aviso').textContent = '';
    hojaDatos.open();
  });
  $('nv-datos-guardar').addEventListener('click', function () {
    if (!datos) { return; }
    var btn = $('nv-datos-guardar');
    btn.disabled = true;
    DN.api('/nueva-venta/cliente/' + datos.id, {body: {
      wa_area: $('nv-d-area').value, wa_numero: $('nv-d-numero').value,
      calle: $('nv-d-calle').value, ciudad: $('nv-d-ciudad').value}}).then(function (r) {
      btn.disabled = false;
      pintarCliente(r.cliente);
      if (!r.cliente.sin_whatsapp) { $('nv-wa-area').value = ''; $('nv-wa-numero').value = ''; }
      hojaDatos.close();
      DN.toast('Listo: se guardaron los datos del cliente.', 'ok');
    }).catch(function (e) {
      btn.disabled = false;
      $('nv-datos-aviso').textContent = e.message;
    });
  });
  // leaving for the customer screen or the picker: the draft goes on when back
  $('nv-ficha').addEventListener('click', function () { guardarBorrador(); marcarVuelta(); });
  $('nv-elegir').addEventListener('click', function () { guardarBorrador(); marcarVuelta(); });

  var nuevoOk = false;
  function nuevoReset() {
    nuevoOk = false;
    $('nv-parecidos').hidden = true;
    $('nv-parecidos').innerHTML = '';
    $('nv-nuevo-crear').textContent = 'Crear y elegir';
    $('nv-nuevo-aviso').textContent = '';
  }
  $('nv-nuevo-abrir').addEventListener('click', function () {
    if (!hojaNuevo) { return; }
    nuevoReset();
    ['nv-n-area', 'nv-n-numero', 'nv-n-calle', 'nv-n-ciudad'].forEach(function (id) { $(id).value = ''; });
    // what was searched is most likely the name
    $('nv-n-nombre').value = $('nv-q-cliente').value.trim();
    hojaNuevo.open();
  });
  ['nv-n-nombre', 'nv-n-area', 'nv-n-numero'].forEach(function (id) {
    $(id).addEventListener('input', nuevoReset);
  });
  $('nv-parecidos').addEventListener('click', function (ev) {
    var b = ev.target.closest('button[data-cli]');
    if (!b) { return; }
    hojaNuevo.close();
    elegirCliente({id: +b.dataset.cli});
  });
  $('nv-nuevo-crear').addEventListener('click', function () {
    var btn = $('nv-nuevo-crear');
    btn.disabled = true;
    DN.api('/nueva-venta/cliente', {body: {
      nombre: $('nv-n-nombre').value, wa_area: $('nv-n-area').value, wa_numero: $('nv-n-numero').value,
      calle: $('nv-n-calle').value, ciudad: $('nv-n-ciudad').value, nuevo_ok: nuevoOk ? '1' : ''}})
      .then(function (r) {
        btn.disabled = false;
        if (r.parecidos) {
          $('nv-parecidos').innerHTML = '<p class="nv-meta"><b>Puede que ya esté cargado.</b> Si es uno de ' +
            'estos, elegilo:</p>' + r.parecidos.map(function (p) {
              return '<button type="button" class="nv-item" data-cli="' + (+p.id) + '"><b>' + h(p.name) +
                '</b><small>' + h([p.why, p.detail].filter(Boolean).join(' · ')) + '</small></button>';
            }).join('');
          $('nv-parecidos').hidden = false;
          nuevoOk = true;
          btn.textContent = 'No es ninguno: crear igual';
          return;
        }
        hojaNuevo.close();
        DN.toast('Listo: se creó ' + r.cliente.nombre + '.', 'ok');
        elegirCliente(r.cliente);
      }).catch(function (e) {
        btn.disabled = false;
        $('nv-nuevo-aviso').textContent = e.message;
      });
  });

  // ------------------------------------------------------------ start

  $('nv-q-cliente').addEventListener('input', function () {
    clearTimeout(espera);
    espera = setTimeout(buscarClientes, 250);
  });
  $('nv-q-prod').addEventListener('input', pintarProductos);
  $('nv-cambiar').addEventListener('click', function () {
    $('nv-cliente-id').value = '';
    $('nv-elegido').hidden = true;
    $('nv-cliente-extra').hidden = true;
    $('nv-cliente-acc').hidden = true;
    $('nv-card').hidden = true;
    if (DN.deuda) { DN.deuda($('nv-deuda'), null); }
    $('nv-buscar-cliente').hidden = false;
    $('nv-q-cliente').value = '';
    $('nv-q-cliente').focus();
    listo();
    buscarClientes();
  });
  // 19.0.1.129.102: the point of sale counts for the button and the draft
  $('nv-entrega-id').addEventListener('change', function () { listo(); });
  // 129.49 hotfix «Agregar a este cliente» (order screen, counter
  // delivery): /nueva-venta?cliente=<id>[&salida=mostrador] starts a new
  // sale with that customer picked (the server checks he may be sold to)
  // and, when this user has it, the suggested exit. The query is dropped
  // once read, so a reload offers the draft as usual.
  function preseleccion() {
    var q = (window.location && window.location.search) || '';
    var c = /[?&]cliente=(\d+)/.exec(q);
    if (!c || /[?&]volver=/.test(q)) { return null; }
    var s = /[?&]salida=([a-z]+)/.exec(q);
    if (window.history && history.replaceState) {
      try { history.replaceState(history.state, '', window.location.pathname); } catch (e) { /* old */ }
    }
    return {id: +c[1], salida: s ? s[1] : ''};
  }

  // the cursor in the search when the sale starts empty (not when a draft
  // is offered or taken up)
  var pre = preseleccion();
  var qs = (window.location && window.location.search) || '';
  // 19.0.1.129.102: ?borrador=<id> takes a draft up again («Seguir»);
  // ?nueva=1 starts empty (what was open is already in «Borradores»)
  var seguir = /[?&]borrador=(\d+)/.exec(qs);
  if (/[?&]nueva=1/.test(qs)) { borrarBorrador(); }
  if ((seguir || /[?&]nueva=1/.test(qs)) && window.history && history.replaceState) {
    try { history.replaceState(history.state, '', window.location.pathname); } catch (e) { /* old */ }
  }
  var sinBorrador = !leerBorrador();
  if (seguir) {
    sinBorrador = false;
    DN.api('/nueva-venta/borrador/' + seguir[1]).then(function (r) {
      var b = deServidor(r.datos);
      try { localStorage.setItem(KEY, JSON.stringify(b)); } catch (e) { /* full or private */ }
      elegirCliente(b.cliente, b);
    }).catch(function (e) { error(e.message); });
  } else if (pre) {
    var radio = pre.salida && DN.$('input[name=salida][value="' + pre.salida + '"]', form);
    if (radio) { radio.checked = true; }
    elegirCliente({id: pre.id});
    sinBorrador = false;
  } else {
    ofrecerBorrador();
  }
  buscarClientes();
  if (sinBorrador) { $('nv-q-cliente').focus(); }
}());
