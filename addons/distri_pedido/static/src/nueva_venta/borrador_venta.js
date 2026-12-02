/* 19.0.1.129.102: the autosave of «Nueva venta»'s draft, shared by the phone
 * (nueva_venta.js) and the PC (planilla.js). The sale being typed is a real
 * order on the server, «Borrador» (controllers/borrador_venta.py,
 * POST /nueva-venta/borrador): this file sends the screen there a moment
 * after every change, one request at a time, and says how it went
 * («Guardando…», «Borrador S00731 · Guardado 10:14», «Sin conexión: se guarda
 * cuando vuelva»). The browser's own copy (localStorage) stays as the buffer
 * of what could not be sent yet.
 *
 *   var b = DNBorrador.crear({alCambiar: fn(estado), alGuardar: fn(r),
 *                             alCerrar: fn(r)});
 *   b.poner({id, v, nombre})   the draft this screen goes on with (or null)
 *   b.guardar(datos)           schedule a save of the screen
 *   b.ahora()                  send what is pending now; a Promise
 *   b.pausar()                 before an exit: drop what is pending, wait for
 *                              the request in flight; a Promise of srv
 *   b.soltar()                 the sale left the draft (loaded, discarded,
 *                              «Nueva»): nothing more is sent; a Promise
 *                              that waits for the request in flight
 *
 * estado: {clase: '' | 'guardando' | 'ok' | 'sin' | 'err', texto, srv}. */
(function () {
  'use strict';
  var DEMORA = 1200;
  var REINTENTO = 8000;
  var URL_GUARDAR = '/nueva-venta/borrador';

  function texto(nombre, guardado) {
    return 'Borrador' + (nombre ? ' ' + nombre : '') + (guardado ? ' · Guardado ' + guardado : '');
  }

  function csrf() {
    var m = typeof document !== 'undefined' && document.querySelector('meta[name="csrf-token"]');
    return m ? m.content : '';
  }

  function crear(opts) {
    opts = opts || {};
    var srv = {id: 0, v: 0, nombre: ''};
    var pendiente = null;   // the newest screen not sent yet
    var espera = null;      // the debounce timer
    var vuelo = null;       // the request in flight
    var suelto = false;
    var reintento = null;
    var gen = 0;            // grows when the screen moves to another sale

    function decir(clase, t) {
      if (opts.alCambiar) { opts.alCambiar({clase: clase, texto: t, srv: srv}); }
    }

    function cuerpo(datos) {
      var fd = new FormData();
      fd.append('csrf_token', csrf());
      fd.append('datos', JSON.stringify(datos));
      if (srv.id) { fd.append('borrador_id', srv.id); fd.append('version', srv.v); }
      return fd;
    }

    function enviar() {
      clearTimeout(espera);
      espera = null;
      clearTimeout(reintento);
      reintento = null;
      if (suelto || !pendiente) { return vuelo || Promise.resolve(null); }
      if (vuelo) { return vuelo.then(enviar); }
      var datos = pendiente;
      var mia = gen;
      pendiente = null;
      vuelo = fetch(URL_GUARDAR, {method: 'POST', body: cuerpo(datos), credentials: 'same-origin',
        headers: {'X-Distri-Fetch': '1', 'Accept': 'application/json'}})
        .then(function (r) {
          var tipo = r.headers.get('Content-Type') || '';
          if (tipo.indexOf('json') === -1) { return {ok: false, error: 'No se pudo guardar el borrador (' + r.status + ').'}; }
          return r.json();
        })
        .then(function (r) {
          vuelo = null;
          if (suelto || mia !== gen) { return r; }
          if (r.ok && r.vacio) { decir('', ''); return r; }
          if (r.ok) {
            srv = {id: r.id, v: r.version, nombre: r.nombre};
            decir('ok', texto(r.nombre, r.guardado));
            if (opts.alGuardar) { opts.alGuardar(r, srv); }
          } else if (r.viejo || r.cerrado) {
            // another screen went on with this draft, or it is an order now
            suelto = true;
            pendiente = null;
            // an order now (or discarded): what is typed here from now on is
            // another sale, never posted over that one
            if (r.cerrado) { srv = {id: 0, v: 0, nombre: ''}; }
            decir('err', r.error || 'El borrador cambió en otra pantalla.');
            if (opts.alCerrar) { opts.alCerrar(r); }
            return r;
          } else {
            decir('err', r.error || 'No se pudo guardar el borrador.');
          }
          if (pendiente && !espera) { return enviar(); }
          return r;
        }, function () {
          // no connection: what was typed stays pending and goes later
          vuelo = null;
          if (suelto || mia !== gen) { return null; }
          if (!pendiente) { pendiente = datos; }
          decir('sin', 'Sin conexión: se guarda cuando vuelva');
          reintento = setTimeout(enviar, REINTENTO);
          return null;
        });
      return vuelo;
    }

    var api = {
      srv: function () { return srv; },
      poner: function (s) {
        srv = s && s.id ? {id: +s.id, v: +s.v || 0, nombre: s.nombre || ''} : {id: 0, v: 0, nombre: ''};
        suelto = false;
        gen += 1;
        pendiente = null;
        clearTimeout(espera);
        espera = null;
        decir(srv.id ? 'ok' : '', srv.id ? texto(srv.nombre, '') : '');
      },
      guardar: function (datos) {
        if (suelto) { return; }
        pendiente = datos;
        decir('guardando', 'Guardando…');
        clearTimeout(espera);
        espera = setTimeout(enviar, DEMORA);
      },
      ahora: function () { return enviar(); },
      // before an exit: nothing pending is sent, the request in flight (it
      // may be creating the draft) is waited for; then srv() is final
      pausar: function () {
        pendiente = null;
        clearTimeout(espera);
        clearTimeout(reintento);
        espera = reintento = null;
        return (vuelo || Promise.resolve(null)).then(function () { return srv; }, function () { return srv; });
      },
      soltar: function () {
        suelto = true;
        pendiente = null;
        clearTimeout(espera);
        clearTimeout(reintento);
        espera = reintento = null;
        gen += 1;
        srv = {id: 0, v: 0, nombre: ''};
        decir('', '');
        return (vuelo || Promise.resolve(null)).then(function () { return null; });
      },
      activo: function () { return !suelto; }
    };

    if (typeof window !== 'undefined') {
      // leaving the page: what is pending goes with a beacon
      window.addEventListener('pagehide', function () {
        if (suelto || !pendiente || !navigator.sendBeacon) { return; }
        try { navigator.sendBeacon(URL_GUARDAR, cuerpo(pendiente)); pendiente = null; } catch (e) { /* old browser */ }
      });
      window.addEventListener('online', function () { if (pendiente && !suelto) { enviar(); } });
    }
    return api;
  }

  var DNBorrador = {crear: crear, texto: texto, DEMORA: DEMORA};
  if (typeof window !== 'undefined') { window.DNBorrador = DNBorrador; }
  if (typeof module !== 'undefined' && module.exports) { module.exports = DNBorrador; }
}());
