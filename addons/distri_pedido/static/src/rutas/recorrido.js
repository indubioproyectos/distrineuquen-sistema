/* «Ruta sugerida», phase 2 (controllers/recorrido.py, models/ruta_plan.py):
 * the route map and its visit order, for administración and gerencia.
 *
 * - The data comes from POST /rutas/recorrido/<id>/datos (the page shows
 *   skeletons meanwhile): the places in order, the OSRM line, km and
 *   minutes, the duration/distance matrix and, once the route left, the
 *   real visits («Plan y real»).
 * - Before the route leaves the order can change: drag from the handle, or
 *   the up/down arrows (touch and keyboard). Every change renumbers the map,
 *   draws a straight preview and recomputes km and minutes from the matrix
 *   at once; a moment later the server sends the line by street. «Guardar
 *   orden» stores it (the driver's «Ruta sugerida» shows it), «Recalcular»
 *   asks OSRM's order again (unsaved until «Guardar orden»).
 * - List and map are linked: hovering a row lights its pin, a pin lights and
 *   scrolls to its row.
 * - OSRM down: the list without the line and the km, and a notice.
 * Vanilla ES5 on the kit (window.DN) and Leaflet (window.L).
 */
(function () {
  'use strict';

  var DN = window.DN, L = window.L, doc = document, body = doc.body;
  if (!DN || !body.classList.contains('rc')) { return; }
  var ID = body.getAttribute('data-route');
  var EDIT = body.getAttribute('data-editable') === '1';
  var STARTED = body.getAttribute('data-started') === '1';
  var BASE = '/rutas/recorrido/' + ID;
  var COLORS = { line: '#00806f', casing: '#ffffff', real: '#52657d', preview: '#00806f' };
  var nf1 = window.Intl ? new Intl.NumberFormat('es-AR', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) : null;
  var nf0 = window.Intl ? new Intl.NumberFormat('es-AR') : null;

  var S = {
    data: null,       // the last answer of the server
    rows: [],         // the places in the current (maybe unsaved) order
    dirty: false,     // the order on screen is not the saved one
    tab: STARTED ? 'real' : 'plan',
    hot: null,        // the place index lit on both sides
    seq: 0,           // answers older than the last request are dropped
    busy: false
  };
  var M = { map: null, pins: {}, depot: null, plan: null, casing: null, preview: null, real: null, fitted: false };

  function $(sel, el) { return (el || doc).querySelector(sel); }
  function h(v) { return DN.h(v == null ? '' : v); }
  function km(meters) {
    var v = meters / 1000;
    return (nf1 ? nf1.format(v) : String(Math.round(v * 10) / 10).replace('.', ',')) + ' km';
  }
  function num(n) { return nf0 ? nf0.format(n) : String(n); }
  function dur(min) {
    min = Math.round(min);
    if (min < 60) { return min + ' min'; }
    var m = min % 60;
    return Math.floor(min / 60) + ' h ' + (m < 10 ? '0' : '') + m + ' min';
  }
  function plural(n, one, many) { return num(n) + ' ' + (n === 1 ? one : many); }

  // ------------------------------------------------------------ server

  function load(extra, after) {
    var fd = new FormData();
    Object.keys(extra || {}).forEach(function (k) { fd.append(k, extra[k]); });
    var mine = ++S.seq;
    return DN.api(BASE + '/datos', { body: fd, timeout: 30000 }).then(function (d) {
      if (mine !== S.seq) { return; }
      apply(d, after);
    });
  }

  function apply(d, keepOrder) {
    S.data = d;
    if (!keepOrder) { S.rows = d.places.slice(); }
    else {
      // keep the rows the admin sees; take the server's times and line
      var by = {};
      d.places.forEach(function (p) { by[p.idx] = p; });
      S.rows = S.rows.map(function (r) { return by[r.idx] || r; });
    }
    S.dirty = !!d.dirty || (keepOrder && S.dirty);
    render();
    drawMap(!M.fitted);
  }

  function ids() {
    var out = [];
    S.rows.forEach(function (r) { r.stop_ids.forEach(function (id) { out.push(id); }); });
    return out.join(',');
  }

  var refreshTimer = null;
  function refreshSoon() {
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(function () {
      load({ orden: ids() }, true).catch(DN.fail);
    }, 450);
  }

  function save() {
    if (S.busy) { return; }
    S.busy = true; render();
    var fd = new FormData();
    fd.append('orden', ids());
    S.seq++;
    DN.api(BASE + '/guardar', { body: fd, timeout: 30000 }).then(function (d) {
      S.busy = false;
      S.dirty = false;
      apply(d, false);
      var saved = $('[data-rc-saved]');
      if (saved) { saved.textContent = d.route.saved || ''; }
      DN.toast(d.message || 'Orden guardado.', 'ok');
    }, function (e) { S.busy = false; render(); DN.fail(e); });
  }

  function recalc() {
    if (S.busy) { return; }
    S.busy = true; render();
    load({ recalcular: '1' }, false).then(function () {
      S.busy = false; render();
      DN.toast('Orden recalculado por calle. Guardalo para que lo vea el repartidor.', 'ok');
    }, function (e) { S.busy = false; render(); DN.fail(e); });
  }

  function clearPlan() {
    DN.confirm('¿Volver al orden automático? El repartidor deja de ver el orden guardado.', 'Volver al automático')
      .then(function (yes) {
        if (!yes) { return; }
        S.seq++;
        DN.api(BASE + '/quitar', { body: new FormData() }).then(function (d) {
          S.dirty = false;
          apply(d, false);
          var saved = $('[data-rc-saved]');
          if (saved) { saved.textContent = ''; }
          DN.toast(d.message || 'Listo.', 'ok');
        }, DN.fail);
      });
  }

  // ------------------------------------------------------------ local totals

  // km and minutes of the order on screen, from the matrix (instant)
  function totals() {
    var d = S.data, mx = d && d.matrix;
    if (!mx) { return null; }
    var n = mx.durations.length - 1, t = 0, m = 0, cur = 0, svc = d.service_min * 60, offs = {};
    S.rows.forEach(function (r) {
      t += mx.durations[cur][r.idx]; m += mx.distances[cur][r.idx];
      offs[r.idx] = t / 60; t += svc; cur = r.idx;
    });
    if (S.rows.length) { t += mx.durations[cur][n]; m += mx.distances[cur][n]; }
    return { meters: m, minutes: t / 60, drive: (t - svc * S.rows.length) / 60, offs: offs };
  }

  // ------------------------------------------------------------ render

  function render() {
    var d = S.data;
    if (!d) { return; }
    renderKpis(d);
    renderHead(d);
    if (STARTED && S.tab === 'real' && d.real) { renderReal(d); } else { renderPlan(d); }
    var save = $('[data-rc-save]'), rec = $('[data-rc-recalc]');
    if (save) {
      save.disabled = S.busy || !(S.dirty || (d.source === 'sistema' && d.osrm)) || !S.rows.length;
      save.textContent = S.busy ? 'Guardando…' : 'Guardar orden';
    }
    if (rec) { rec.disabled = S.busy || !d.osrm || S.rows.length < 2; }
    var dirty = $('[data-rc-dirty]');
    if (dirty) { dirty.hidden = !S.dirty; }
    var notice = $('[data-rc-notice]');
    notice.hidden = !d.notice;
    notice.textContent = d.notice || '';
  }

  function kpi(label, value, sub, cls) {
    return '<div class="rc-kpi' + (cls ? ' ' + cls : '') + '"><span class="rc-kpi__lbl">' + h(label) + '</span>' +
      '<b class="rc-kpi__val">' + value + (sub ? '<small>' + h(sub) + '</small>' : '') + '</b></div>';
  }
  function cmp(label, plan, real, delta, realLabel) {
    return '<div class="rc-kpi"><span class="rc-kpi__lbl">' + h(label) + '</span><div class="rc-kpi__cmp">' +
      '<span>Plan<b>' + h(plan || '—') + '</b></span><span class="rc-real">' + h(realLabel || 'Real') + '<b>' + h(real || '—') + '</b></span>' +
      (delta ? '<em class="rc-kpi__delta">' + h(delta) + '</em>' : '') + '</div></div>';
  }

  function renderKpis(d) {
    var box = $('[data-rc-kpis]'), r = d.route, places = d.places.length + d.missing.length;
    var tt = totals();
    if (STARTED && d.real) {
      var x = d.real, visited = x.visits.length;
      var delta = '';
      if (x.km != null && d.km != null && !x.running) {
        var diff = x.km - d.km;
        delta = (diff >= 0 ? '+' : '−') + (nf1 ? nf1.format(Math.abs(diff)) : Math.abs(diff)) + ' km';
      }
      var tdelta = '';
      if (x.elapsed_min != null && d.total_min != null && !x.running) {
        var dm = x.elapsed_min - d.total_min;
        tdelta = (dm >= 0 ? '+' : '−') + dur(Math.abs(dm));
      }
      box.innerHTML =
        kpi('Visitadas', num(visited) + '<small>de ' + num(places) + '</small>', '') +
        cmp('Distancia', d.km_text, x.km_text, delta, x.running ? 'Real, hasta ahora' : 'Real') +
        cmp('Tiempo', d.total_text, x.elapsed_text, tdelta, x.running ? 'Real, en curso' : 'Real') +
        kpi('Fuera de orden', num(x.out_count), x.out_count ? (x.out_count === 1 ? 'parada' : 'paradas') : 'todo en orden',
          x.out_count ? 'rc-kpi--amber' : '');
      return;
    }
    var dist = tt ? km(tt.meters) : (d.km_text || '—');
    var time = tt ? dur(tt.minutes) : (d.total_text || '—');
    box.innerHTML =
      kpi('Paradas', num(places), r.stop_count !== places ? plural(r.stop_count, 'pedido', 'pedidos') : '') +
      kpi('Bultos', num(r.parcel_count), '') +
      kpi('Distancia', h(dist), d.osrm ? 'por calle' : 'sin datos del mapa') +
      kpi('Tiempo estimado', h(time), d.osrm ? 'con ' + d.service_min + ' min por parada' : '');
  }

  function renderHead(d) {
    var title = $('[data-rc-side-title]'), src = $('[data-rc-source]');
    if (STARTED && S.tab === 'real') {
      title.textContent = 'Plan y real';
      var x = d.real || {};
      src.innerHTML = h(x.started_at ? 'Salió ' + x.started_at + (x.ended_at ? ' · cerró ' + x.ended_at : ' · en reparto') : '') +
        (x.track_points ? '' : ' · <span class="rc-chip">Sin marcas GPS</span>');
      return;
    }
    title.textContent = STARTED ? 'Orden planeado' : 'Orden de visita';
    var text;
    if (S.dirty) { text = 'Cambiaste el orden: guardalo para que lo vea el repartidor.'; }
    else if (d.source === 'guardado') {
      text = STARTED ? 'El orden que guardó administración.' : 'Guardado: el repartidor ve este orden en «Ruta sugerida».';
    } else if (!d.osrm) { text = 'Sin el servidor de mapas: las paradas van en el orden de la lista.'; }
    else if (STARTED) { text = 'No se guardó un orden: es el automático por calle desde la salida.'; }
    else { text = 'Automático por calle. Guardalo si querés dejarlo fijo.'; }
    src.innerHTML = h(text) + (EDIT && d.source === 'guardado' && !S.dirty ?
      ' <button type="button" class="rc-link" data-rc-clear="">Volver al automático</button>' : '');
  }

  var ICON_UP = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 15l6-6 6 6"/></svg>';
  var ICON_DOWN = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';
  var ICON_GRIP = '<svg width="14" height="18" viewBox="0 0 14 24" fill="currentColor" aria-hidden="true"><circle cx="4" cy="6" r="1.7"/><circle cx="10" cy="6" r="1.7"/><circle cx="4" cy="12" r="1.7"/><circle cx="10" cy="12" r="1.7"/><circle cx="4" cy="18" r="1.7"/><circle cx="10" cy="18" r="1.7"/></svg>';
  var ICON_HOME = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 11l8-7 8 7v9h-5v-6h-6v6H4z"/></svg>';

  function sub(p) {
    var bits = [];
    if (p.address) { bits.push(p.address); }
    else if (p.town) { bits.push(p.town); }
    var meta = [];
    if (p.orders > 1) { meta.push(p.orders + ' pedidos'); }
    if (p.parcels) { meta.push(plural(p.parcels, 'bulto', 'bultos')); }
    return { line: bits.join(''), meta: meta.join(' · ') };
  }

  function rowPlan(p, k, n) {
    var s = sub(p), off = '', eta = '';
    var tt = S._tt;
    if (STARTED) { eta = p.eta || ''; off = p.eta_offset ? '+' + p.eta_offset : ''; }
    else if (tt && tt.offs[p.idx] != null) { eta = '+' + dur(tt.offs[p.idx]); off = ''; }
    else if (p.eta_offset) { eta = '+' + p.eta_offset; }
    var warn = [];
    if (p.closed) { warn.push('Puede llegar con el local cerrado' + (p.hours ? ' (' + p.hours + ')' : '')); }
    if (p.doubtful) { warn.push('Ubicación dudosa'); }
    var edit = EDIT;
    return '<li class="rc-row' + (edit ? ' rc-row--edit' : '') + (S.hot === p.idx ? ' hot' : '') + '" data-idx="' + p.idx + '"' +
      (edit ? ' draggable="true"' : '') + '>' +
      (edit ? '<span class="rc-grip" data-rc-grip="" title="Arrastrar para cambiar el orden">' + ICON_GRIP + '</span>' : '') +
      '<span class="rc-n' + (p.eton ? ' rc-n--eton' : '') + '">' + (k + 1) + '</span>' +
      '<div class="rc-who"><b title="' + h(p.name) + '">' + h(p.name) + '</b>' +
      (s.line ? '<span title="' + h(s.line) + '">' + h(s.line) + '</span>' : '') +
      (s.meta ? '<span>' + h(s.meta) + '</span>' : '') +
      (warn.length ? '<span class="rc-warn">' + h(warn.join(' · ')) + '</span>' : '') + '</div>' +
      '<div class="rc-end">' +
      (eta ? '<span class="rc-eta">' + h(eta) + '</span>' : (S.data.osrm ? '<span class="rc-eta rc-eta--sk"></span>' : '')) +
      (off ? '<span class="rc-off">' + h(off) + '</span>' : '') +
      (edit ? '<span class="rc-move"><button type="button" class="rc-mv" data-rc-up="" aria-label="Subir ' + h(p.name) + '"' +
        (k === 0 ? ' disabled' : '') + '>' + ICON_UP + '</button><button type="button" class="rc-mv" data-rc-down="" aria-label="Bajar ' +
        h(p.name) + '"' + (k === n - 1 ? ' disabled' : '') + '>' + ICON_DOWN + '</button></span>' : '') +
      '</div></li>';
  }

  function depotRow(text) {
    return '<div class="rc-depotrow' + (EDIT ? ' rc-depotrow--edit' : '') + '"><i>' + ICON_HOME + '</i>' + h(text) + '</div>';
  }

  function missingHtml(d) {
    if (!d.missing.length) { return ''; }
    return '<section class="rc-sec"><h3>Sin ubicación <span class="rc-count dn-num">' + d.missing.length + '</span></h3>' +
      '<p>No están en el mapa ni en el cálculo: el repartidor las ubica en el momento.</p><ul>' +
      d.missing.map(function (p) {
        return '<li><b>' + h(p.name) + '</b><span>' + h(p.address || 'Sin dirección cargada') + '</span></li>';
      }).join('') + '</ul></section>';
  }

  function renderPlan(d) {
    var list = $('[data-rc-list]'), extra = $('[data-rc-extra]');
    S._tt = STARTED ? null : totals();
    list.className = 'rc-list rc-list--rail' + (EDIT ? ' rc-list--edit' : '');
    if (!S.rows.length && !d.missing.length) {
      list.innerHTML = '';
      extra.innerHTML = '<div class="rc-empty"><b>Esta ruta no tiene pedidos todavía</b>' +
        '<span>Sumá pedidos desde Planificación y el recorrido aparece acá.</span></div>';
      return;
    }
    var n = S.rows.length;
    list.innerHTML = S.rows.map(function (p, k) { return rowPlan(p, k, n); }).join('');
    extra.innerHTML = (n ? depotRow('Vuelve al depósito' + (S._tt ? ' · ' + dur(S._tt.minutes) + ' en total' : '')) : '') +
      missingHtml(d);
    if (n) {
      var first = doc.createElement('div');
      first.innerHTML = depotRow(STARTED && d.route.departed ? 'Sale del depósito · ' + d.route.departed : 'Sale del depósito');
      list.parentNode.querySelectorAll('.rc-depotrow--start').forEach(function (el) { el.remove(); });
      first.firstChild.classList.add('rc-depotrow--start');
      list.parentNode.insertBefore(first.firstChild, list);
    }
  }

  function renderReal(d) {
    var list = $('[data-rc-list]'), extra = $('[data-rc-extra]'), x = d.real;
    list.parentNode.querySelectorAll('.rc-depotrow--start').forEach(function (el) { el.remove(); });
    list.className = 'rc-list';
    if (!x.visits.length) {
      list.innerHTML = '';
      extra.innerHTML = '<div class="rc-empty"><b>Todavía no hay visitas marcadas</b>' +
        '<span>Cuando el repartidor marque «Llegué» o cierre una visita, aparece acá con su hora.</span></div>' +
        pendingHtml(x) + missingHtml(d);
      return;
    }
    list.innerHTML = '<li class="rc-cmp-head" aria-hidden="true"><span>#</span><span>Cliente</span><span>Plan</span><span>Real</span></li>' +
      x.visits.map(function (v) {
        var cls = 'rc-row rc-cmp' + (v.out ? ' out' : '') + (S.hot === v.idx && v.idx ? ' hot' : '');
        var info = [];
        if (v.plan_n) { info.push('Planeada ' + v.plan_n + '.ª'); } else { info.push('Sin ubicación'); }
        if (v.state) { info.push(v.state); }
        return '<li class="' + cls + '"' + (v.idx ? ' data-idx="' + v.idx + '"' : '') + '>' +
          '<span class="rc-n' + (v.out ? ' rc-n--out' : '') + (v.missing ? ' rc-n--plain' : '') + '">' + v.n + '</span>' +
          '<div class="rc-who"><b title="' + h(v.name) + '">' + h(v.name) + '</b><span>' + h(info.join(' · ')) + '</span>' +
          (v.out ? '<span><span class="rc-chip rc-chip--amber">Fuera del orden planeado</span></span>' : '') + '</div>' +
          '<span class="rc-t rc-t--plan">' + h(v.plan_at || '—') + '</span>' +
          '<span class="rc-t">' + h(v.at || '—') + '</span></li>';
      }).join('');
    extra.innerHTML = pendingHtml(x) + missingHtml(d) +
      (x.out_count ? '<p class="rc-help" style="padding:12px 4px 0;background:none">«Fuera del orden planeado»: las paradas que, ' +
        'para seguir el plan, se habrían visitado en otro momento. Es informativo.</p>' : '');
  }

  function pendingHtml(x) {
    if (!x.pending.length) { return ''; }
    return '<section class="rc-sec rc-pending"><h3>' + (x.running ? 'Faltan visitar' : 'Sin visita marcada') +
      ' <span class="rc-count dn-num">' + x.pending.length + '</span></h3><ul>' +
      x.pending.map(function (p) { return '<li data-idx="' + p.idx + '"><b>' + p.n + '. ' + h(p.name) + '</b></li>'; }).join('') +
      '</ul></section>';
  }

  // ------------------------------------------------------------ map

  function initMap() {
    if (!L) { return; }
    var el = $('#rc-map');
    M.map = L.map(el, { zoomControl: true, attributionControl: true, scrollWheelZoom: true, zoomSnap: 0.25 });
    M.map.attributionControl.setPrefix(false);
    var tiles = body.getAttribute('data-tiles');
    if (tiles) {
      L.tileLayer(tiles, { maxZoom: 19, attribution: body.getAttribute('data-tiles-credit') || '' }).addTo(M.map);
    }
    M.map.setView([-38.952, -68.12], 12);
  }

  function pinIcon(n, cls) {
    return L.divIcon({ className: 'rc-pin' + (cls ? ' ' + cls : ''), html: '<b>' + n + '</b>', iconSize: [28, 28], iconAnchor: [14, 14] });
  }

  function drawMap(fit) {
    if (!M.map || !S.data) { return; }
    var d = S.data, map = M.map;
    [M.plan, M.casing, M.preview, M.real, M.depot].forEach(function (layer) { if (layer) { map.removeLayer(layer); } });
    Object.keys(M.pins).forEach(function (k) { map.removeLayer(M.pins[k]); });
    M.pins = {};
    var bounds = L.latLngBounds([d.depot]);
    var started = STARTED && d.real;
    var real = started ? d.real : null;
    var line = d.line && !S.dirtyPreview ? d.line : null;
    if (line && line.length > 1) {
      // once it left, the plan is a soft wide band under the real track
      M.casing = L.polyline(line, { color: COLORS.casing, weight: started ? 0 : 9, opacity: 0.95, lineJoin: 'round' }).addTo(map);
      M.plan = L.polyline(line, { color: COLORS.line, weight: started ? 8 : 5, opacity: started ? 0.28 : 0.95,
        lineJoin: 'round' }).addTo(map);
      bounds.extend(M.plan.getBounds());
    } else if (S.rows.length && S.dirtyPreview) {
      // a straight preview while the line by street is on its way
      var pts = [d.depot].concat(S.rows.map(function (r) { return [r.lat, r.lng]; })).concat([d.depot]);
      M.preview = L.polyline(pts, { color: COLORS.preview, weight: 3, opacity: 0.6, dashArray: '6 8' }).addTo(map);
    }
    if (real && real.line && real.line.length > 1) {
      M.real = L.polyline(real.line, { color: COLORS.real, weight: 3, opacity: 0.95, dashArray: '8 6', lineJoin: 'round' }).addTo(map);
      bounds.extend(M.real.getBounds());
    }
    var visit = {};
    if (real) { real.visits.forEach(function (v) { if (v.idx) { visit[v.idx] = v; } }); }
    // the last places first, so the first ones sit on top
    S.rows.slice().reverse().forEach(function (p) {
      var k = S.rows.indexOf(p) + 1, cls = p.eton ? 'rc-pin--eton' : '';
      var v = visit[p.idx];
      if (v) { cls += v.out ? ' rc-pin--out' : ' rc-pin--done'; }
      if (S.hot === p.idx) { cls += ' rc-pin--hot'; }
      var pin = L.marker([p.lat, p.lng], { icon: pinIcon(k, cls), riseOnHover: true, keyboard: false })
        .bindTooltip('<b>' + k + '. ' + h(p.name) + '</b>' + (p.address ? '<span>' + h(p.address) + '</span>' : '') +
          (v ? '<span>Real: ' + h(v.at) + (v.out ? ' · fuera del orden planeado' : '') + '</span>' : ''),
          { direction: 'top', offset: [0, -16], className: 'rc-tip' })
        .addTo(map);
      pin.on('mouseover', function () { light(p.idx, false); });
      pin.on('mouseout', function () { light(null, false); });
      pin.on('click', function () { light(p.idx, true); });
      M.pins[p.idx] = pin;
      bounds.extend([p.lat, p.lng]);
    });
    M.depot = L.marker(d.depot, {
      icon: L.divIcon({ className: 'rc-depot', html: '<b>' + ICON_HOME + '</b>', iconSize: [34, 34], iconAnchor: [17, 17] }),
      zIndexOffset: 2000, keyboard: false
    }).bindTooltip('<b>Depósito</b><span>Sale y vuelve acá</span>', { direction: 'top', offset: [0, -18], className: 'rc-tip' }).addTo(map);
    var empty = $('.rc-map__empty');
    if (!S.rows.length) {
      if (!empty) {
        $('.rc-map').insertAdjacentHTML('beforeend', '<div class="rc-map__empty"><span>' +
          (d.missing.length ? 'Ninguna parada tiene ubicación todavía.' : 'Sin paradas para mostrar.') + '</span></div>');
      }
    } else if (empty) { empty.remove(); }
    if (fit) {
      M.fitted = true;
      M.bounds = bounds;
      fitAll();
    } else { M.bounds = bounds; }
  }

  function fitAll() {
    if (!M.map || !M.bounds) { return; }
    if (M.bounds.getNorthEast().equals(M.bounds.getSouthWest())) { M.map.setView(M.bounds.getCenter(), 14); return; }
    M.map.fitBounds(M.bounds, { paddingTopLeft: [56, 56], paddingBottomRight: [56, 72], maxZoom: 16 });
  }

  // one place lit on the map and in the list
  function light(idx, scroll) {
    if (S.hot === idx && !scroll) { return; }
    var prev = S.hot;
    S.hot = idx;
    [prev, idx].forEach(function (i) {
      var pin = i != null && M.pins[i];
      if (pin && pin._icon) { pin._icon.classList.toggle('rc-pin--hot', i === idx); }
    });
    if (idx != null && M.pins[idx]) { M.pins[idx].setZIndexOffset(1000); }
    if (prev != null && prev !== idx && M.pins[prev]) { M.pins[prev].setZIndexOffset(0); }
    Array.prototype.forEach.call(doc.querySelectorAll('[data-rc-list] .rc-row[data-idx]'), function (row) {
      row.classList.toggle('hot', +row.getAttribute('data-idx') === idx);
    });
    if (scroll && idx != null) {
      var row = $('[data-rc-list] .rc-row[data-idx="' + idx + '"]');
      if (row) {
        row.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        row.classList.remove('moved'); void row.offsetWidth; row.classList.add('moved');
      }
    }
  }

  // ------------------------------------------------------------ reorder

  function move(from, to) {
    if (from === to || from < 0 || to < 0 || from >= S.rows.length || to >= S.rows.length) { return; }
    var row = S.rows.splice(from, 1)[0];
    S.rows.splice(to, 0, row);
    S.dirty = true;
    S.dirtyPreview = true;
    render();
    drawMap(false);
    var el = $('[data-rc-list] .rc-row[data-idx="' + row.idx + '"]');
    if (el) { el.classList.add('moved'); }
    S.dirtyPreview = false;
    refreshSoon();
  }

  function indexOfRow(el) {
    var idx = +el.getAttribute('data-idx');
    for (var k = 0; k < S.rows.length; k++) { if (S.rows[k].idx === idx) { return k; } }
    return -1;
  }

  var drag = { from: -1, armed: false };
  doc.addEventListener('mousedown', function (ev) {
    drag.armed = !!(ev.target.closest && ev.target.closest('[data-rc-grip]'));
  });
  doc.addEventListener('dragstart', function (ev) {
    var row = ev.target.closest && ev.target.closest('.rc-row--edit');
    if (!row || !EDIT || S.tab === 'real') { return; }
    if (!drag.armed) { ev.preventDefault(); return; }
    drag.from = indexOfRow(row);
    row.classList.add('drag');
    ev.dataTransfer.effectAllowed = 'move';
    try { ev.dataTransfer.setData('text/plain', String(row.getAttribute('data-idx'))); } catch (e) { /* IE */ }
  });
  doc.addEventListener('dragover', function (ev) {
    var row = drag.from >= 0 && ev.target.closest && ev.target.closest('.rc-row--edit');
    if (!row) { return; }
    ev.preventDefault();
    var box = row.getBoundingClientRect(), top = ev.clientY < box.top + box.height / 2;
    Array.prototype.forEach.call(doc.querySelectorAll('.over-top,.over-bottom'), function (el) {
      if (el !== row) { el.classList.remove('over-top', 'over-bottom'); }
    });
    row.classList.toggle('over-top', top);
    row.classList.toggle('over-bottom', !top);
  });
  doc.addEventListener('drop', function (ev) {
    var row = drag.from >= 0 && ev.target.closest && ev.target.closest('.rc-row--edit');
    if (!row) { return; }
    ev.preventDefault();
    var to = indexOfRow(row), after = row.classList.contains('over-bottom'), from = drag.from;
    if (after) { to += 1; }
    if (from < to) { to -= 1; }
    drag.from = -1;
    move(from, to);
  });
  doc.addEventListener('dragend', function () {
    drag.from = -1; drag.armed = false;
    Array.prototype.forEach.call(doc.querySelectorAll('.drag,.over-top,.over-bottom'), function (el) {
      el.classList.remove('drag', 'over-top', 'over-bottom');
    });
  });

  // ------------------------------------------------------------ events

  doc.addEventListener('click', function (ev) {
    var t = ev.target.closest ? ev.target : null;
    if (!t) { return; }
    var el;
    if ((el = t.closest('[data-rc-up]')) || (el = t.closest('[data-rc-down]'))) {
      var k = indexOfRow(el.closest('.rc-row'));
      var to = el.hasAttribute('data-rc-up') ? k - 1 : k + 1;
      move(k, to);
      var again = $('[data-rc-list] .rc-row:nth-child(' + (to + 1) + ') [' + (el.hasAttribute('data-rc-up') ? 'data-rc-up' : 'data-rc-down') + ']');
      if (again && !again.disabled) { again.focus(); }
      return;
    }
    if (t.closest('[data-rc-save]')) { save(); return; }
    if (t.closest('[data-rc-recalc]')) { recalc(); return; }
    if (t.closest('[data-rc-clear]')) { clearPlan(); return; }
    if (t.closest('[data-rc-fit]')) { fitAll(); return; }
    if ((el = t.closest('[data-rc-tab]'))) {
      S.tab = el.getAttribute('data-rc-tab');
      Array.prototype.forEach.call(doc.querySelectorAll('[data-rc-tab]'), function (b) {
        var on = b === el;
        b.classList.toggle('on', on);
        b.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      render();
      return;
    }
    if ((el = t.closest('[data-rc-list] .rc-row[data-idx], .rc-pending li[data-idx]')) && !t.closest('button')) {
      var idx = +el.getAttribute('data-idx');
      light(idx, false);
      var pin = M.pins[idx];
      if (pin) { M.map.panTo(pin.getLatLng(), { animate: true }); pin.openTooltip(); }
    }
  });
  doc.addEventListener('mouseover', function (ev) {
    var el = ev.target.closest && ev.target.closest('[data-rc-list] .rc-row[data-idx], .rc-pending li[data-idx]');
    if (el) { light(+el.getAttribute('data-idx'), false); }
  });
  doc.addEventListener('mouseout', function (ev) {
    var el = ev.target.closest && ev.target.closest('[data-rc-list] .rc-row[data-idx], .rc-pending li[data-idx]');
    if (el && !(ev.relatedTarget && el.contains(ev.relatedTarget))) { light(null, false); }
  });
  window.addEventListener('beforeunload', function (ev) {
    if (S.dirty) { ev.preventDefault(); ev.returnValue = ''; }
  });

  function fail(e) {
    var list = $('[data-rc-list]');
    list.innerHTML = '';
    $('[data-rc-extra]').innerHTML = '<div class="rc-empty"><b>No se pudo cargar el recorrido</b><span>' + h(e.message) +
      '</span><button type="button" class="rt-btn rt-btn--ghost rt-btn--sm" onclick="location.reload()">Probar de nuevo</button></div>';
    Array.prototype.forEach.call(doc.querySelectorAll('.rc-kpi--load .rc-kpi__val'), function (el) {
      el.classList.remove('rc-sk'); el.textContent = '—';
    });
  }

  initMap();
  load({}, false).catch(fail);
  window.DNRecorrido = { state: function () { return S; }, map: function () { return M; }, move: move };
})();
