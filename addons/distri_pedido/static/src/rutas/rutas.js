/* «Planificación de rutas» (19.0.1.110.0, controllers/rutas.py). Vanilla JS
 * on the kit (window.DN). Every change is one POST to /rutas/accion/<action>
 * answered with the board's HTML, which replaces #rt-board; the rules live
 * on the server (models/planificacion.py). The board refreshes itself every
 * 15 s while nobody is using it.
 *
 * 19.0.1.129.125 (owner-approved horizontal design):
 * - Pick orders: a click toggles a card, Shift+click picks the range from
 *   the last one in the same lane, Ctrl/Cmd+click adds. With something
 *   picked a navy bar at the bottom offers «Mover a [1] [2] …»; the keys
 *   1–9 send it to «Ruta N» (the lane's key badge), Esc lets it go. One
 *   POST per batch (mover_varios): the server applies its rules order by
 *   order and says what did not move.
 * - «Deshacer» for 10 s after every move (also Ctrl+Z): the server moves
 *   them back with the same rules (deshacer).
 * - Drag with pointer events (mouse, pen, and touch after a long press):
 *   a ghost «N pedidos · N bultos», the mouse wheel moves the page while
 *   dragging, the page scrolls on its own near the edges (faster closer to
 *   them), and the lane under the pointer says «Soltar: +X bultos → Y de
 *   CAP» (amber over the vehicle's capacity). The «Mover a…» menu of every
 *   card stays for touch and keyboard.
 * - A route already «En reparto» takes orders after a confirmation, and
 *   gives back a pending one (to «Por asignar» or to another route) after
 *   one too («Sí, sacarlo»): one dialog per move, also when both ends are
 *   on the road; «Reabrir carga» asks the reason.
 * The pure helpers are window.DNRutas (tests/data/rutas_v129_125.js).
 */
(function () {
  'use strict';
  var doc = document;

  // ------------------------------------------------------- pure helpers

  /** 1234 -> «1.234» (Argentine thousands). */
  function fmt(n) {
    var v = Math.round(Number(n) || 0);
    var s = String(Math.abs(v)).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
    return (v < 0 ? '−' : '') + s;
  }
  function plural(n, one, many) { return fmt(n) + ' ' + (Number(n) === 1 ? one : many); }

  /** What a lane says while cards hover it. moving = {count, parcels} of
   *  the cards not already there; parcels and cap of the lane (cap 0 =
   *  unknown); kind: 'route', 'road' (on the road) or 'depot'. */
  function dropBadge(moving, parcels, cap, kind) {
    var after = (Number(parcels) || 0) + (Number(moving.parcels) || 0);
    var plus = '+' + plural(moving.parcels, 'bulto', 'bultos');
    var full = !!cap && kind !== 'depot' && after > cap;
    var text;
    if (kind === 'depot') {
      text = 'Soltar: ' + plural(moving.count, 'pedido vuelve', 'pedidos vuelven') + ' a «Por asignar»';
    } else {
      text = (kind === 'road' ? 'Sumar en reparto: ' : 'Soltar: ') + plus + ' → ' +
        (cap ? fmt(after) + ' de ' + fmt(cap) : plural(after, 'bulto', 'bultos'));
    }
    return { text: text, full: full };
  }

  /** The ids from `a` to `b` (both included) in the order of `ids`; just
   *  [b] when `a` is not there. */
  function rangeIds(ids, a, b) {
    var i = ids.indexOf(a), j = ids.indexOf(b);
    if (j < 0) { return []; }
    if (i < 0) { return [b]; }
    return ids.slice(Math.min(i, j), Math.max(i, j) + 1);
  }

  /** The ghost of a drag: «3 pedidos · 14 bultos» and «A, B y 1 más». */
  function ghostLines(items) {
    var parcels = items.reduce(function (t, x) { return t + (Number(x.parcels) || 0); }, 0);
    var names = items.map(function (x) { return x.client || ''; });
    var who = names.length <= 1 ? (names[0] || '') : names.length === 2 ? names[0] + ' y ' + names[1] :
      names[0] + ', ' + names[1] + ' y ' + plural(names.length - 2, 'más', 'más');
    return { title: plural(items.length, 'pedido', 'pedidos') + ' · ' + plural(parcels, 'bulto', 'bultos'),
             names: who };
  }

  /** Auto-scroll while dragging: px per frame, negative upwards. Only
   *  inside the `edge` px under `top` (the sticky block's bottom) or over
   *  `bottom`; faster closer to the edge (quadratic), at most `max`. */
  function edgeSpeed(y, top, bottom, edge, max) {
    var d = 0;
    if (y >= top && y < top + edge) { d = -(top + edge - y) / edge; }
    else if (y > bottom - edge && y <= bottom + edge) { d = Math.min(1, (y - (bottom - edge)) / edge); }
    if (!d) { return 0; }
    var v = Math.ceil(max * d * d);
    return d < 0 ? -v : v;
  }

  /** A wheel event's delta in px (lines and pages too). */
  function wheelPixels(delta, mode, page) {
    if (mode === 1) { return delta * 16; }
    if (mode === 2) { return delta * (page || 800); }
    return delta;
  }

  /** The lane id for key «1»–«9» among [{key, id}], else null. */
  function keyLane(key, lanes) {
    for (var i = 0; i < lanes.length; i += 1) {
      if (String(lanes[i].key) === String(key)) { return lanes[i].id; }
    }
    return null;
  }

  window.DNRutas = { fmt: fmt, plural: plural, dropBadge: dropBadge, rangeIds: rangeIds,
                     ghostLines: ghostLines, edgeSpeed: edgeSpeed, wheelPixels: wheelPixels,
                     keyLane: keyLane };

  var board = doc.getElementById('rt-board');
  if (!board) { return; }

  // 19.0.1.129.125: «Ver detalle» stays as the planner left it
  var DETAIL_KEY = 'dn.rutas.detalle';
  function detailOn() { try { return localStorage.getItem(DETAIL_KEY) === '1'; } catch (e) { return false; } }
  function paintDetail() {
    var on = doc.body.classList.contains('rt-detail');
    Array.prototype.forEach.call(doc.querySelectorAll('[data-rt-detail]'), function (b) {
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }
  doc.body.classList.toggle('rt-detail', detailOn());
  paintDetail();

  // ------------------------------------------------------------ state

  var REFRESH_MS = 15000;
  var UNDO_MS = 10000;
  var DRAG_PX = 6;
  var LONG_PRESS_MS = 380;
  var EDGE = 96;
  var EDGE_MAX = 28;
  var body = doc.body;
  var fecha = body.getAttribute('data-fecha') || '';
  var selbar = doc.getElementById('rt-selbar');
  var undoEl = doc.getElementById('rt-undo');
  var live = doc.getElementById('rt-live');
  var progress = doc.getElementById('rt-progress');
  var busy = false;
  var press = null;      // a pointer down on a card, not a drag yet
  var drag = null;       // the drag in progress
  var picked = {};       // order id -> true
  var anchor = null;     // the last card clicked (Shift+click ranges)
  var undo = null;       // {moves, timer}
  var swallowClick = false;
  var progressTimer = null;
  var lastTouch = Date.now();
  var DESKTOP = window.matchMedia ? window.matchMedia('(min-width: 1024px)') : null;
  var REDUCED = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  function desktop() { return !!(DESKTOP && DESKTOP.matches); }
  function reduced() { return !!(REDUCED && REDUCED.matches); }

  function ready(fn) {
    if (window.DN && DN.ready) { fn(); } else { doc.addEventListener('dn:ready', fn); }
  }
  function h(v) { return window.DN ? DN.h(v) : String(v == null ? '' : v); }
  function toast(text, kind) {
    if (window.DN) { DN.toast(text, kind); } else if (text) { window.alert(text); }
  }
  function say(text) { if (live) { live.textContent = text; } }
  function typing() {
    var el = doc.activeElement;
    return !!el && /^(SELECT|INPUT|TEXTAREA)$/.test(el.tagName) && !el.classList.contains('rt-sel');
  }

  // the sticky block sits under the navy bar (its height wraps on small
  // screens); the bottom bar of the role (ui_v2) lifts the floating bars
  function layout() {
    var bar = doc.querySelector('.rt-bar');
    if (bar) { body.style.setProperty('--rt-top', bar.offsetHeight + 'px'); }
    body.classList.toggle('rt-has-nav', !!doc.querySelector('.dn-bottom'));
  }

  // ------------------------------------------------------------ cards

  function all(sel, el) { return Array.prototype.slice.call((el || board).querySelectorAll(sel)); }
  function cards() { return all('.rt-card[data-order]'); }
  function cardOf(id) { return board.querySelector('.rt-card[data-order="' + id + '"]'); }
  function info(card) {
    return { id: card.getAttribute('data-order'), from: card.getAttribute('data-from') || '0',
             parcels: Number(card.getAttribute('data-parcels')) || 0,
             client: card.getAttribute('data-client') || '' };
  }
  function depotLane() { return board.querySelector('.rt-lane--depot'); }
  function laneById(id) {
    return String(id) === '0' ? depotLane() : board.querySelector('.rt-lane[data-drop="' + id + '"]');
  }
  function laneTitle(lane) { return lane ? lane.getAttribute('data-title') || '' : ''; }
  function targetLanes() {
    return all('.rt-lane[data-drop]').filter(function (l) { return l.getAttribute('data-drop') !== '0'; });
  }
  function keyLanes() {
    return targetLanes().map(function (l) {
      return { key: l.getAttribute('data-key') || '', id: l.getAttribute('data-drop') };
    });
  }

  // ------------------------------------------------------------ selection

  function pickedCards() {
    return cards().filter(function (c) { return picked[c.getAttribute('data-order')]; });
  }
  function setPicked(card, on) {
    var id = card.getAttribute('data-order');
    if (on) { picked[id] = true; } else { delete picked[id]; }
    card.classList.toggle('is-sel', on);
    card.setAttribute('aria-pressed', on ? 'true' : 'false');
    var box = card.querySelector('.rt-sel');
    if (box) { box.checked = on; }
  }
  function clearPicked() {
    pickedCards().forEach(function (c) { setPicked(c, false); });
    picked = {};
    anchor = null;
    renderPicked();
  }
  function pickedIds() { return pickedCards().map(function (c) { return c.getAttribute('data-order'); }); }

  function renderPicked() {
    // ids no longer on the board (moved by someone else) are let go
    var list = pickedCards();
    var now = {};
    list.forEach(function (c) { now[c.getAttribute('data-order')] = true; });
    picked = now;
    body.classList.toggle('rt-picking', list.length > 0);
    var depotCount = list.filter(function (c) { return c.getAttribute('data-from') === '0'; }).length;
    var mark = board.querySelector('[data-rt-picked]');
    if (mark) {
      mark.hidden = !depotCount;
      mark.textContent = plural(depotCount, 'elegido', 'elegidos');
    }
    if (!selbar) { return; }
    if (!list.length) { selbar.hidden = true; selbar.innerHTML = ''; return; }
    var items = list.map(info);
    var lines = ghostLines(items);
    var froms = {};
    items.forEach(function (x) { froms[x.from] = true; });
    var buttons = targetLanes().map(function (l) {
      var id = l.getAttribute('data-drop');
      var key = l.getAttribute('data-key');
      var road = l.getAttribute('data-road') === '1';
      return '<button type="button" class="rt-selbar__to' + (road ? ' rt-selbar__to--road' : '') + '" data-rt-to="' + h(id) +
        '" title="' + h((road ? 'Sumar a la ' : 'Mover a la ') + laneTitle(l) + (road ? ' (en reparto)' : '')) + '">' +
        (key ? '<kbd>' + h(key) + '</kbd>' : '') + h(laneTitle(l)) + (road ? ' · en reparto' : '') + '</button>';
    });
    if (Object.keys(froms).some(function (f) { return f !== '0'; })) {
      buttons.push('<button type="button" class="rt-selbar__to" data-rt-to="0">Por asignar</button>');
    }
    selbar.innerHTML = '<span class="rt-selbar__count dn-num">' + h(lines.title) + '</span>' +
      '<span class="rt-selbar__lbl">Mover a</span><span class="rt-selbar__routes">' +
      (buttons.join('') || '<span class="rt-selbar__lbl">No hay rutas abiertas</span>') + '</span>' +
      '<button type="button" class="rt-selbar__cancel" data-rt-cancel="">Cancelar <kbd>Esc</kbd></button>';
    selbar.hidden = false;
    say(lines.title + ' elegidos');
  }

  function toggleCard(card, ev) {
    var id = card.getAttribute('data-order');
    if (ev && ev.shiftKey && anchor && cardOf(anchor)) {
      var lane = card.closest('.rt-lane');
      var other = cardOf(anchor).closest('.rt-lane');
      if (lane === other) {
        var ids = all('.rt-card[data-order]', lane).filter(function (c) { return !c.hidden; })
          .map(function (c) { return c.getAttribute('data-order'); });
        rangeIds(ids, anchor, id).forEach(function (x) { setPicked(cardOf(x), true); });
        renderPicked();
        return;
      }
    }
    setPicked(card, !picked[id]);
    anchor = id;
    renderPicked();
  }

  // ------------------------------------------------------------ server

  function setBusy(on) {
    busy = on;
    board.classList.toggle('rt-busy', on);
    clearTimeout(progressTimer);
    if (!progress) { return; }
    if (on) {
      progressTimer = setTimeout(function () { progress.hidden = false; }, 150);
    } else {
      progress.hidden = true;
    }
  }

  function paint(html) {
    if (typeof html !== 'string') { return; }
    var q = board.querySelector('[data-rt-buscar]');
    var text = q ? q.value : '';
    var focused = q && doc.activeElement === q;
    var caret = focused ? q.selectionStart : null;
    var chip = board.querySelector('.rt-zchip.on');
    var zone = chip ? chip.getAttribute('data-rt-zona') : '';
    var depotBody = board.querySelector('.rt-lane--depot .rt-lane__body');
    var depotY = depotBody ? depotBody.scrollTop : 0;
    // the folded groups («Rutas en reparto», «Rutas que ya volvieron») keep their state
    var outOpen = all('.rt-out[open]', board).map(function (d) { return d.getAttribute('data-rt-out'); });
    var y = window.pageYOffset;
    var keep = Object.keys(picked);
    board.innerHTML = html;
    paintDetail();
    all('.rt-out', board).forEach(function (d) {
      if (outOpen.indexOf(d.getAttribute('data-rt-out')) !== -1) { d.setAttribute('open', ''); }
    });
    var q2 = board.querySelector('[data-rt-buscar]');
    if (q2 && text) { q2.value = text; }
    if (q2 && focused) {
      q2.focus();
      try { q2.setSelectionRange(caret, caret); } catch (e) { /* type=search in old browsers */ }
    }
    if (zone) {
      var chip2 = board.querySelector('.rt-zchip[data-rt-zona="' + zone + '"]');
      if (chip2) { pickZone(chip2); }
    }
    var depotBody2 = board.querySelector('.rt-lane--depot .rt-lane__body');
    if (depotBody2) { depotBody2.scrollTop = depotY; }
    // the page is long: a repaint keeps its place
    if (window.pageYOffset !== y) { window.scrollTo(0, y); }
    picked = {};
    keep.forEach(function (id) { var c = cardOf(id); if (c) { setPicked(c, true); } });
    filter();
    renderPicked();
  }

  /** One action. opts.undoable: the answer's `undo` goes to «Deshacer»;
   *  opts.clear: the selection is let go when it worked. Resolves with the
   *  answer, or null when it failed (the board is fetched again). */
  function send(action, data, opts) {
    opts = opts || {};
    if (busy) { return Promise.resolve(null); }
    setBusy(true);
    var form = new FormData();
    form.append('fecha', fecha);
    Object.keys(data || {}).forEach(function (k) { form.append(k, data[k]); });
    return DN.api('/rutas/accion/' + action, { body: form }).then(function (j) {
      if (opts.clear) { picked = {}; anchor = null; }
      paint(j.html);
      if (opts.undoable && j.undo) { showUndo(j.message, j.undo); } else if (j.message) { toast(j.message, 'ok'); }
      return j;
    }, function (e) {
      DN.fail(e);
      return refresh(true).then(function () { return null; });
    }).then(function (j) {
      setBusy(false);
      lastTouch = Date.now();
      return j;
    });
  }

  function idle() {
    return !busy && !drag && !press && !Object.keys(picked).length &&
      !doc.querySelector('.rt-board details[open]:not(.rt-out), .dn-sheet.open') &&
      !(doc.activeElement && board.contains(doc.activeElement) && typing());
  }

  function refresh(force) {
    if (!force && (!idle() || doc.visibilityState !== 'visible' || Date.now() - lastTouch < 4000)) {
      return Promise.resolve();
    }
    return DN.api('/rutas/tablero?fecha=' + encodeURIComponent(fecha)).then(function (j) {
      if (force || idle()) { paint(j.html); }
    }, function () { /* offline: the next refresh tries again */ });
  }

  // ------------------------------------------------------------ moving

  /** The cards go to their lane at once (dimmed) while the server answers. */
  function optimistic(ids, lane) {
    var list = lane.querySelector('.rt-lane__body');
    if (!list) { return; }
    all('.rt-lane__empty, .rt-none, .rt-empty:not([data-rt-nomatch])', list).forEach(function (e) { e.remove(); });
    lane.classList.remove('rt-lane--none');
    var before = list.querySelector('[data-rt-nomatch]');
    ids.forEach(function (id) {
      var c = cardOf(id);
      if (!c) { return; }
      c.classList.remove('is-sel', 'is-lifted');
      c.classList.add('is-pending');
      list.insertBefore(c, before);
    });
  }

  /** The orders `ids` to lane `laneId` ('0' = «Por asignar»). */
  function moveTo(ids, laneId) {
    var lane = laneById(laneId);
    if (!lane || busy) { return; }
    ids = ids.filter(function (id) {
      var c = cardOf(id);
      return c && c.getAttribute('data-from') !== String(laneId);
    });
    if (!ids.length) {
      toast('Ya ' + (pickedIds().length === 1 ? 'está' : 'están') + ' en ' +
        (String(laneId) === '0' ? '«Por asignar»' : 'la ' + laneTitle(lane)) + '.', 'ok');
      return;
    }
    var road = lane.getAttribute('data-road') === '1';
    var off = offRoad(ids);
    function go(handoff) {
      optimistic(ids, lane);
      var data = { order_ids: ids.join(','), route_id: laneId };
      if (handoff) { data.handoff = handoff; }
      // nothing to undo on the road (the server sends no `undo` either)
      send('mover_varios', data, { undoable: !road && !off.count, clear: true });
    }
    if (road || off.count) {
      askRoad({ to: road ? laneTitle(lane) : '', toTitle: String(laneId) === '0' ? '' : laneTitle(lane),
                from: off.titles, offCount: off.count, count: ids.length })
        .then(function (handoff) { if (handoff) { go(handoff); } });
    } else {
      go(null);
    }
  }

  /** 19.0.1.129.125: the orders of `ids` that leave a route on the road
   *  ({count, titles of those routes}). */
  function offRoad(ids) {
    var seen = {}, out = { count: 0, titles: [] };
    ids.forEach(function (id) {
      var c = cardOf(id);
      var from = c ? c.getAttribute('data-from') : '0';
      var l = from !== '0' ? laneById(from) : null;
      if (!l || l.getAttribute('data-road') !== '1') { return; }
      out.count += 1;
      if (!seen[from]) { seen[from] = true; out.titles.push(laneTitle(l)); }
    });
    return out;
  }

  // ------------------------------------------------------------ «Deshacer»

  function hideUndo() {
    if (!undo) { return; }
    clearTimeout(undo.timer);
    undo = null;
    if (undoEl) { undoEl.hidden = true; undoEl.innerHTML = ''; }
  }
  function showUndo(text, moves) {
    hideUndo();
    if (!undoEl) { toast(text, 'ok'); return; }
    undo = { moves: moves, timer: setTimeout(hideUndo, UNDO_MS) };
    undoEl.innerHTML = '<span class="rt-undo__txt">' + h(text) + '</span>' +
      '<button type="button" class="rt-undo__btn" data-rt-undo="">Deshacer</button>' +
      '<button type="button" class="rt-undo__x" data-rt-undo-x="" aria-label="Cerrar">×</button>' +
      '<span class="rt-undo__bar" aria-hidden="true"></span>';
    undoEl.hidden = false;
  }
  function runUndo() {
    if (!undo || busy) { return; }
    var moves = undo.moves;
    hideUndo();
    send('deshacer', { moves: moves }, { clear: true });
  }

  // ------------------------------------------------------------ dialogs

  /** A bottom sheet of the kit; `setup(el, done)` wires it, done(value)
   *  closes it and resolves with value (null when cancelled). */
  function dialog(html, setup) {
    return new Promise(function (resolve) {
      var el = doc.createElement('div');
      el.className = 'dn-sheet rt-dlg';
      el.id = 'rt-dlg';
      el.setAttribute('role', 'dialog');
      el.setAttribute('aria-modal', 'true');
      el.innerHTML = html;
      doc.body.appendChild(el);
      var sheet = DN.sheet(el);
      var answer = null;
      sheet.onclose = function () { el.remove(); resolve(answer); };
      setup(el, function (value) { answer = value; sheet.close(); });
      sheet.open();
    });
  }

  // 19.0.1.129.125: a confirmation, not a question about the goods. One
  // dialog per move: to a route on the road (o.to), off one or more
  // (o.from, o.offCount orders), or both at once. o.toTitle: the target
  // route ('' = «Por asignar»). Resolves with 'confirmed' or null.
  function askRoad(o) {
    function what(n) { return n === 1 ? 'este pedido' : 'estos ' + fmt(n) + ' pedidos'; }
    var one = o.count === 1;
    var from = o.from.map(function (t) { return 'la ' + t; }).join(' y ');
    var title, text, ok;
    if (o.offCount && o.to) {
      title = 'Pasar de ' + from + ' a la ' + o.to + ', que ya salieron';
      text = '¿Seguro que querés pasar ' + what(o.count) + ' a la ' + o.to + '? Las dos están repartiendo: ' +
        (one ? 'desaparece' : 'desaparecen') + ' del celular del repartidor de ' + from + ' y ' +
        (one ? 'le aparece' : 'le aparecen') + ' al de la ' + o.to + ' como una visita más.';
      ok = one ? 'Sí, pasarlo' : 'Sí, pasarlos';
    } else if (o.offCount) {
      one = o.offCount === 1;
      title = 'Sacar de ' + from + ', que ya ' + (o.from.length === 1 ? 'salió' : 'salieron');
      text = '¿Seguro que querés sacarle ' + what(o.offCount) + '? Está repartiendo: ' +
        (one ? 'desaparece' : 'desaparecen') + ' del celular del repartidor y ' +
        (o.toTitle ? (one ? 'pasa' : 'pasan') + ' a la ' + o.toTitle : (one ? 'vuelve' : 'vuelven') + ' a «Por asignar»') + '.';
      ok = one ? 'Sí, sacarlo' : 'Sí, sacarlos';
    } else {
      title = 'La ' + o.to + ' ya salió';
      text = '¿Seguro que querés sumarle ' + what(o.count) + '? Está repartiendo: le aparece en el celular ' +
        'del repartidor como una visita más.';
      ok = 'Sí, sumarlo';
    }
    return dialog(
      '<h2>' + h(title) + '</h2><p>' + h(text) + '</p>' +
      '<div class="dn-grid2"><button type="button" class="dn-btn dn-btn--ghost" data-dn-close="">Cancelar</button>' +
      '<button type="button" class="dn-btn" data-ok="">' + h(ok) + '</button></div>',
      function (el, done) {
        el.querySelector('[data-ok]').addEventListener('click', function () { done('confirmed'); });
      });
  }

  function askReopen(title, controlled) {
    return dialog(
      '<h2>Reabrir la carga de la ' + h(title) + '</h2>' +
      '<p>' + (controlled ? h(controlled) + '. ' : '') + 'Al reabrirla podés sumar o sacar pedidos, y el depósito ' +
      'la controla de nuevo antes de salir.</p>' +
      '<label for="rt-dlg-motivo"><b>Motivo</b></label>' +
      '<textarea id="rt-dlg-motivo" maxlength="200" placeholder="Por ejemplo: falta sumar un pedido que se armó tarde"></textarea>' +
      '<span class="rt-dlg__err" hidden="hidden" role="alert">Escribí el motivo.</span>' +
      '<div class="dn-grid2"><button type="button" class="dn-btn dn-btn--ghost" data-dn-close="">Cancelar</button>' +
      '<button type="button" class="dn-btn" data-ok="">Reabrir carga</button></div>',
      function (el, done) {
        var area = el.querySelector('textarea');
        var err = el.querySelector('.rt-dlg__err');
        function ok() {
          var reason = area.value.replace(/\s+/g, ' ').trim();
          if (!reason) { err.hidden = false; area.focus(); return; }
          done(reason);
        }
        el.querySelector('[data-ok]').addEventListener('click', ok);
        area.addEventListener('keydown', function (ev) {
          if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); ok(); }
        });
        setTimeout(function () { area.focus(); }, 0);
      });
  }

  // ------------------------------------------------------------ filter

  function pickZone(chip) {
    all('.rt-zchip').forEach(function (c) {
      var on = c === chip;
      c.classList.toggle('on', on);
      c.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
  }
  function filter() {
    var q = board.querySelector('[data-rt-buscar]');
    var text = q ? q.value.trim().toLowerCase() : '';
    var chip = board.querySelector('.rt-zchip.on');
    var zone = chip ? chip.getAttribute('data-rt-zona') : '';
    var total = 0, shown = 0, dropped = false;
    all('.rt-lane--depot .rt-card').forEach(function (c) {
      total += 1;
      var ok = (!text || (c.getAttribute('data-search') || '').indexOf(text) !== -1) &&
        (!zone || c.getAttribute('data-zona') === zone);
      c.hidden = !ok;
      if (ok) { shown += 1; } else if (picked[c.getAttribute('data-order')]) { setPicked(c, false); dropped = true; }
    });
    var none = board.querySelector('[data-rt-nomatch]');
    if (none) { none.hidden = !total || shown > 0; }
    // the routes keep every stop on screen: what does not match fades
    all('.rt-lanes .rt-card').forEach(function (c) {
      c.classList.toggle('is-dim', !!text && (c.getAttribute('data-search') || '').indexOf(text) === -1);
    });
    if (dropped) { renderPicked(); }
  }

  // ------------------------------------------------------------ dragging

  function cancelPress() {
    if (press) { clearTimeout(press.timer); press = null; }
  }

  function clearOver() {
    all('.rt-over').forEach(function (l) { l.classList.remove('rt-over'); });
  }

  function setOver(lane) {
    if (drag.over === lane) { return; }
    clearOver();
    drag.over = lane;
    if (!lane) { return; }
    var id = lane.getAttribute('data-drop');
    var moving = drag.items.filter(function (x) { return x.from !== id; });
    var badge = lane.querySelector('.rt-drop-badge');
    var kind = id === '0' ? 'depot' : lane.getAttribute('data-road') === '1' ? 'road' : 'route';
    var b = dropBadge({ count: moving.length, parcels: moving.reduce(function (t, x) { return t + x.parcels; }, 0) },
                      Number(lane.getAttribute('data-parcels')) || 0, Number(lane.getAttribute('data-cap')) || 0, kind);
    if (badge) {
      badge.textContent = b.text;
      badge.classList.toggle('is-full', b.full);
    }
    lane.classList.add('rt-over');
  }

  function hitTest() {
    if (!drag) { return; }
    var el = doc.elementFromPoint(drag.x, drag.y);
    var lane = el && el.closest ? el.closest('.rt-lane[data-drop]') : null;
    if (lane) {
      var id = lane.getAttribute('data-drop');
      // the lane every dragged card comes from takes nothing
      if (drag.items.every(function (x) { return x.from === id; })) { lane = null; }
    }
    setOver(lane);
  }

  function placeGhost() {
    var t = 'translate(' + (drag.x + 14) + 'px,' + (drag.y + 12) + 'px)';
    drag.ghost.style.transform = reduced() ? t : t + ' rotate(-2deg)';
  }

  function scrollEdges() {
    if (!drag) { return; }
    var head = desktop() ? doc.querySelector('.rt-head') : doc.querySelector('.rt-bar');
    var top = head ? head.getBoundingClientRect().bottom : 0;
    var bottom = window.innerHeight - (body.classList.contains('rt-has-nav') ? 76 : 0);
    var v = edgeSpeed(drag.y, top, bottom, EDGE, EDGE_MAX);
    if (v) {
      var before = window.pageYOffset;
      window.scrollBy(0, v);
      if (window.pageYOffset !== before) { hitTest(); }
    }
    drag.raf = window.requestAnimationFrame(scrollEdges);
  }

  function startDrag(x, y) {
    var p = press;
    press = null;
    clearTimeout(p.timer);
    var card = p.card;
    if (!card.isConnected || busy) { return; }
    var id = card.getAttribute('data-order');
    var group = picked[id] ? pickedCards() : [card];
    closeMenus();
    hideUndo();
    var ghost = doc.createElement('div');
    ghost.className = 'rt-ghost';
    var lines = ghostLines(group.map(info));
    ghost.innerHTML = '<b class="dn-num">' + h(lines.title) + '</b><span>' + h(lines.names) + '</span>';
    body.appendChild(ghost);
    drag = { pointerId: p.pointerId, cards: group, items: group.map(info), x: x, y: y, over: null,
             ghost: ghost, raf: 0, card: card };
    group.forEach(function (c) { c.classList.add('is-lifted'); });
    body.classList.add('rt-dragging');
    try { card.setPointerCapture(p.pointerId); } catch (e) { /* the pointer is gone */ }
    if (p.type === 'touch' && navigator.vibrate) { navigator.vibrate(15); }
    placeGhost();
    hitTest();
    drag.raf = window.requestAnimationFrame(scrollEdges);
    say('Arrastrando ' + lines.title + '. Soltalo sobre una ruta; Esc cancela.');
  }

  function endDrag(drop) {
    var d = drag;
    if (!d) { return; }
    drag = null;
    window.cancelAnimationFrame(d.raf);
    d.ghost.remove();
    body.classList.remove('rt-dragging');
    d.cards.forEach(function (c) { c.classList.remove('is-lifted'); });
    try { d.card.releasePointerCapture(d.pointerId); } catch (e) { /* already released */ }
    var lane = d.over;
    clearOver();
    // the click that follows the pointerup is not a pick
    swallowClick = true;
    setTimeout(function () { swallowClick = false; }, 60);
    if (drop && lane) {
      var id = lane.getAttribute('data-drop');
      moveTo(d.items.filter(function (x) { return x.from !== id; }).map(function (x) { return x.id; }), id);
    }
  }

  board.addEventListener('pointerdown', function (ev) {
    if (busy || drag || ev.isPrimary === false) { return; }
    if (ev.pointerType === 'mouse' && ev.button !== 0) { return; }
    var card = ev.target.closest && ev.target.closest('.rt-card[data-order]');
    if (!card || ev.target.closest('.rt-menu, button, a, select, summary, textarea')) { return; }
    lastTouch = Date.now();
    cancelPress();
    press = { card: card, x: ev.clientX, y: ev.clientY, pointerId: ev.pointerId, type: ev.pointerType, timer: null };
    if (ev.pointerType === 'touch') {
      // a finger scrolls the page; a long press lifts the card
      press.timer = setTimeout(function () { if (press) { startDrag(press.x, press.y); } }, LONG_PRESS_MS);
    }
  });

  doc.addEventListener('pointermove', function (ev) {
    if (drag) {
      if (ev.pointerId !== drag.pointerId) { return; }
      ev.preventDefault();
      drag.x = ev.clientX;
      drag.y = ev.clientY;
      placeGhost();
      hitTest();
      return;
    }
    if (!press || ev.pointerId !== press.pointerId) { return; }
    var dx = ev.clientX - press.x, dy = ev.clientY - press.y;
    if (dx * dx + dy * dy < DRAG_PX * DRAG_PX) { return; }
    if (press.type === 'touch') { cancelPress(); return; }
    startDrag(ev.clientX, ev.clientY);
  }, { passive: false });

  doc.addEventListener('pointerup', function (ev) {
    if (drag && ev.pointerId === drag.pointerId) {
      drag.x = ev.clientX;
      drag.y = ev.clientY;
      hitTest();
      endDrag(true);
    }
    cancelPress();
  });
  doc.addEventListener('pointercancel', function (ev) {
    if (drag && ev.pointerId === drag.pointerId) { endDrag(false); }
    cancelPress();
  });
  // a lifted card under a finger: the page does not scroll
  doc.addEventListener('touchmove', function (ev) { if (drag) { ev.preventDefault(); } }, { passive: false });
  board.addEventListener('contextmenu', function (ev) {
    if (drag || (press && press.type === 'touch')) { ev.preventDefault(); }
  });
  // the wheel moves the page while dragging (the browser's own drag and
  // drop did not let it), and the lane under the pointer follows
  window.addEventListener('wheel', function (ev) {
    if (!drag) { return; }
    ev.preventDefault();
    window.scrollBy(0, wheelPixels(ev.deltaY, ev.deltaMode, window.innerHeight));
    window.requestAnimationFrame(hitTest);
  }, { passive: false });
  window.addEventListener('blur', function () { if (drag) { endDrag(false); } cancelPress(); });

  // ------------------------------------------------------------ menus

  function closeMenus(except) {
    all('.rt-menu[open], .rt-lmenu[open], .rt-new[open]', doc).forEach(function (d) {
      if (d !== except && !(except && d.contains(except))) { d.removeAttribute('open'); }
    });
  }

  // a card's menu may sit in the scrolling «Por asignar»: it opens fixed,
  // next to its button, and closes when anything scrolls
  doc.addEventListener('toggle', function (ev) {
    var d = ev.target;
    if (!d.classList || !d.classList.contains('rt-menu')) { return; }
    var list = d.querySelector('.rt-menu__list');
    if (!list) { return; }
    if (!d.open) { list.removeAttribute('style'); return; }
    var r = d.querySelector('summary').getBoundingClientRect();
    list.style.position = 'fixed';
    list.style.right = 'auto';
    list.style.maxHeight = (window.innerHeight - 16) + 'px';
    list.style.overflowY = 'auto';
    var w = list.offsetWidth, ht = list.offsetHeight;
    var left = Math.min(Math.max(8, r.right - w), window.innerWidth - w - 8);
    var top = r.bottom + 4;
    if (top + ht > window.innerHeight - 8 && r.top - ht - 4 > 8) { top = r.top - ht - 4; }
    list.style.left = left + 'px';
    list.style.top = Math.max(8, Math.min(top, window.innerHeight - ht - 8)) + 'px';
  }, true);
  doc.addEventListener('scroll', function () {
    all('.rt-menu[open]', doc).forEach(function (d) { d.removeAttribute('open'); });
  }, true);

  // ------------------------------------------------------------ clicks

  doc.addEventListener('click', function (ev) {
    var t = ev.target;
    var el;
    lastTouch = Date.now();
    if (swallowClick) { ev.preventDefault(); ev.stopPropagation(); return; }
    // one menu open at a time; a click outside closes them
    all('.rt-menu[open], .rt-lmenu[open], .rt-new[open]', doc).forEach(function (d) {
      if (!d.contains(t)) { d.removeAttribute('open'); }
    });
    if ((el = t.closest('[data-rt-undo]'))) {
      runUndo();
    } else if ((el = t.closest('[data-rt-undo-x]'))) {
      hideUndo();
    } else if ((el = t.closest('[data-rt-to]'))) {
      moveTo(pickedIds(), el.getAttribute('data-rt-to'));
    } else if ((el = t.closest('[data-rt-cancel]'))) {
      clearPicked();
    } else if ((el = t.closest('[data-rt-move]'))) {
      closeMenus();
      moveTo([el.getAttribute('data-order')], el.getAttribute('data-rt-move'));
    } else if ((el = t.closest('[data-rt-fix]'))) {
      closeMenus();
      send('fijar', { route_id: el.getAttribute('data-route'), order_id: el.getAttribute('data-order') || '' });
    } else if ((el = t.closest('[data-rt-reparto]'))) {
      // 19.0.1.129.120: one tap, the parcel is a normal delivery
      closeMenus();
      send('reparto', { order_id: el.getAttribute('data-rt-reparto') });
    } else if ((el = t.closest('[data-rt-encomienda]'))) {
      closeMenus();
      send('encomienda', { order_id: el.getAttribute('data-rt-encomienda') });
    } else if ((el = t.closest('[data-rt-mostrador]'))) {
      // 19.0.1.129.129: a counter sale or a depot pickup goes on the truck
      closeMenus();
      send('mostrador', { order_id: el.getAttribute('data-rt-mostrador') });
    } else if ((el = t.closest('[data-rt-retiro]'))) {
      closeMenus();
      send('retiro', { order_id: el.getAttribute('data-rt-retiro') });
    } else if ((el = t.closest('[data-rt-reopen]'))) {
      closeMenus();
      var route = el.getAttribute('data-route');
      askReopen(el.getAttribute('data-title') || '', el.getAttribute('data-controlled') || '').then(function (reason) {
        if (reason) { send('reabrir_carga', { route_id: route, motivo: reason }); }
      });
    } else if ((el = t.closest('[data-rt-detail]'))) {
      var on = !doc.body.classList.contains('rt-detail');
      doc.body.classList.toggle('rt-detail', on);
      try { localStorage.setItem(DETAIL_KEY, on ? '1' : '0'); } catch (e) { /* private mode */ }
      paintDetail();
    } else if ((el = t.closest('[data-rt-pause]'))) {
      var pause = el.getAttribute('data-rt-pause');
      if (pause === '1') {
        DN.confirm('En pausa no se mueve nada y los pedidos que terminen el armado esperan en «Por asignar». ¿Pausar?',
                   'Sí, pausar').then(function (yes) { if (yes) { send('pausa', { paused: '1' }); } });
      } else {
        send('pausa', { paused: '0' });
      }
    } else if ((el = t.closest('[data-rt-zona]'))) {
      pickZone(el);
      filter();
    } else if ((el = t.closest('[data-rt-assign]'))) {
      DN.confirm('Se suman a la ruta los pedidos armados de las zonas elegidas que no están en otra ruta. ¿Seguir?',
                 'Sí, asignar').then(function (yes) {
        if (yes) { send('asignar', { route_id: el.getAttribute('data-route') }); }
      });
    } else if ((el = t.closest('[data-rt-delete]'))) {
      DN.confirm('La ruta no tiene pedidos. ¿La borramos?', 'Sí, borrar').then(function (yes) {
        if (yes) { send('borrar', { route_id: el.getAttribute('data-route') }); }
      });
    } else if ((el = t.closest('[data-rt-next]'))) {
      closeMenus();
      send('nueva', { trip: el.getAttribute('data-trip'), driver_id: el.getAttribute('data-driver') });
    } else if ((el = t.closest('.rt-card[data-order]')) && board.contains(el) && !t.closest('.rt-menu')) {
      // a click picks the card (Shift: a range, Ctrl/Cmd: one more)
      ev.preventDefault();
      toggleCard(el, ev);
    }
  });

  doc.addEventListener('change', function (ev) {
    var t = ev.target;
    if (t.matches('[data-rt-driver]')) {
      send('repartidor', { route_id: t.getAttribute('data-route'), driver_id: t.value });
    } else if (t.matches('[data-rt-fecha]') && t.value) {
      location.replace('/rutas?fecha=' + encodeURIComponent(t.value));
    }
  });

  doc.addEventListener('input', function (ev) {
    if (ev.target.matches('[data-rt-buscar]')) { filter(); }
  });

  doc.addEventListener('submit', function (ev) {
    var form = ev.target;
    var kind = form.getAttribute('data-rt-form');
    if (!kind) { return; }
    ev.preventDefault();
    if (kind === 'nueva') {
      closeMenus();
      send('nueva', { trip: form.trip.value, driver_id: form.driver_id.value });
    } else if (kind === 'zonas') {
      var ids = Array.prototype.filter.call(form.querySelectorAll('input[name=zone]'), function (x) {
        return x.checked;
      }).map(function (x) { return x.value; });
      closeMenus();
      send('zonas', { route_id: form.route_id.value, zone_ids: ids.join(',') });
    }
  });

  // ------------------------------------------------------------ keys

  doc.addEventListener('keydown', function (ev) {
    if (doc.querySelector('.dn-sheet.open')) { return; }
    var card = ev.target.closest && ev.target.closest('.rt-card[data-order]');
    if (ev.key === 'Escape') {
      if (drag) { endDrag(false); return; }
      var open = doc.querySelector('.rt-menu[open], .rt-lmenu[open], .rt-new[open]');
      if (open) { closeMenus(); return; }
      if (Object.keys(picked).length) { clearPicked(); }
      return;
    }
    if (typing()) { return; }
    if ((ev.key === ' ' || ev.key === 'Enter') && card && ev.target === card) {
      ev.preventDefault();
      toggleCard(card, ev);
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && (ev.key === 'z' || ev.key === 'Z') && undo) {
      ev.preventDefault();
      runUndo();
      return;
    }
    if (ev.ctrlKey || ev.metaKey || ev.altKey || !/^[1-9]$/.test(ev.key)) { return; }
    var ids = pickedIds();
    if (!ids.length && card) { ids = [card.getAttribute('data-order')]; }
    if (!ids.length) { return; }
    var lane = keyLane(ev.key, keyLanes());
    if (!lane) {
      toast('No hay una ruta con la tecla ' + ev.key + '.', 'err');
      return;
    }
    ev.preventDefault();
    moveTo(ids, lane);
  });

  ready(function () {
    layout();
    filter();
    renderPicked();
    window.addEventListener('resize', layout);
    setInterval(refresh, REFRESH_MS);
    doc.addEventListener('visibilitychange', function () {
      if (doc.visibilityState === 'visible') { refresh(); }
    });
  });
})();
