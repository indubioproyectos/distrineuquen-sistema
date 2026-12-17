/* Delivery driver app, 19.0.1.129.114: «Ruta sugerida» (phase 1).
 *
 * Loaded after app5.js. The driver's main screen stays HIS reorderable list
 * (app5.js): this file only adds, on that list (and on «Control de carga»
 * before leaving), an optional «Ruta sugerida» card that opens another
 * screen (#sugerida) with:
 *
 * - the km and minutes by street, and the suggested visit order (customer,
 *   address, approximate arrival, «sin ubicación» at the end), computed by
 *   the server (POST /reparto/api/ruta_sugerida, models/ruta_sugerida.py,
 *   the company's own OSRM). Online only: without signal it says so;
 * - «Usar este orden»: copies the suggested order into his list through
 *   app5.js's own commitOrder (kept on the phone, sent by /reparto/api/order
 *   when there is signal: the same offline-safe path as the long-press
 *   drag), with «Deshacer» to put his previous order back;
 * - «Volver a mi lista»: back, nothing changes;
 * - «Cargar en este orden»: the same route reversed, an optional help for
 *   when he asks for his orders at the depot (the depot has no loading
 *   list). If he loads that way, the 129.113 rule (visits = reverse of the
 *   load) leaves his list in the suggested order when he leaves.
 *
 * Never imposed: nothing here runs unless he taps it. Runs only with
 * «Reparto v2» (the reorder lives there); a missing or failing piece never
 * breaks the list (app3.js extHook swallows errors).
 */
(function () {
  "use strict";

  var APP = window.RepartoApp;
  if (!APP) return;

  var API = "/reparto/api/ruta_sugerida";
  var HASH = "sugerida";

  // the last answer, for the route and the pending stops it was asked for
  var S = { key: "", data: null, error: "", loading: false, used: false };
  var undo = null; // {routeId, ids}: his pending order before «Usar este orden»

  function h(v) { return APP.h(v); }
  function route() { return APP.route(); }
  function local() { return APP.local(); }
  function v2() { return window.RepartoV2 || null; }
  function usable() {
    var r = route(), l = local();
    return !!(r && l && !l.closed && r.reparto_v2 && v2() && pendingIds().length >= 2);
  }
  function departed() { var l = local(); return !!(l && l.departed); }
  function pendingIds() {
    return APP.stops().filter(function (s) { return APP.stopState(s) === "pending"; })
      .map(function (s) { return s.id; });
  }
  // which stops are pending, not their order («Usar este orden» reorders them)
  function keyNow() {
    var r = route();
    return r ? r.id + ":" + pendingIds().slice().sort(function (a, b) { return a - b; }).join(",") : "";
  }
  function lastDoneId() {
    var best = null, at = "";
    APP.stops().forEach(function (s) {
      var v = APP.visitOf(s);
      if (!v || APP.stopState(s) === "pending") return;
      var t = v.captured_at || "";
      if (best === null || t >= at) { best = s.id; at = t; }
    });
    return best;
  }
  function onScreen() { return location.hash.replace(/^#/, "").split("/")[0] === HASH; }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function km(n) { return String(Math.round(n * 10) / 10).replace(".", ",") + " km"; }

  // ------------------------------------------------------------ server

  function fetchRoute() {
    var r = route();
    if (!r || S.loading) return;
    if (!APP.online()) { S.error = ""; return; }
    var key = keyNow();
    S.loading = true; S.error = ""; S.key = key; S.used = false;
    APP.fetchWithTimeout(API, { method: "POST", credentials: "same-origin", cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ route_id: r.id, pending_ids: pendingIds(), last_done_id: lastDoneId() }) }, 15000)
      .then(function (res) {
        if (APP.isLoginPage(res)) throw new Error("auth");
        return res.json();
      }).then(function (data) {
        if (data && data.ok) { S.data = data; S.error = ""; }
        else { S.data = null; S.error = (data && data.error) || "No se pudo calcular la ruta sugerida."; }
      }).catch(function (err) {
        S.data = null;
        S.error = err && err.message === "auth" ? "Se cerró la sesión: volvé a entrar a la app." :
          "No se pudo calcular la ruta sugerida (sin conexión o el servidor no responde). Tu lista sigue igual.";
      }).then(function () {
        S.loading = false;
        if (onScreen()) APP.rerender();
      });
  }

  // ------------------------------------------------------------ actions

  function useOrder() {
    var r = route(), lib = v2();
    if (!r || !S.data || !lib || !lib.commitOrder) return;
    if (lib.canDrag && !lib.canDrag()) {
      APP.toast("Tu lista se puede ordenar recién cuando saliste a repartir.", true);
      return;
    }
    var pend = pendingIds(), mine = {};
    pend.forEach(function (id) { mine[id] = true; });
    var order = (S.data.order || []).filter(function (id) { return mine[id]; });
    pend.forEach(function (id) { if (order.indexOf(id) < 0) order.push(id); });
    undo = { routeId: r.id, ids: pend };
    S.used = true;
    lib.commitOrder(order); // saves on the phone, sends when there is signal, redraws
    APP.toast("Listo: tu lista quedó en el orden sugerido.");
  }

  function undoOrder() {
    var r = route(), lib = v2();
    if (!r || !undo || undo.routeId !== r.id || !lib || !lib.commitOrder) return;
    var ids = undo.ids;
    undo = null;
    S.used = false;
    lib.commitOrder(ids);
    APP.toast("Volvió tu orden de antes.");
  }

  // ------------------------------------------------------------ the card on the list

  function entryHtml() {
    if (!usable()) return "";
    var r = route();
    var back = undo && undo.routeId === r.id ?
      '<div class="rs-undo"><span>Usaste la ruta sugerida.</span><button class="link" data-a6="undo">Deshacer</button></div>' : "";
    if (!APP.online()) {
      return '<div class="card rs-entry off" aria-disabled="true"><b>Ruta sugerida</b>' +
        "<span>Necesita conexión. Tu lista sigue igual.</span></div>" + back;
    }
    return '<a class="card rs-entry" href="#' + HASH + '"><b>Ruta sugerida ›</b><span>' +
      (departed() ? "Km, minutos y un orden por calle. Lo usás solo si querés." :
        "Km, minutos y en qué orden cargar. Solo una ayuda.") + "</span></a>" + back;
  }

  // ------------------------------------------------------------ the screen

  function rowHtml(p, n, load) {
    var bits = [];
    if (p.eton) bits.push(plural(p.orders, "encomienda", "encomiendas") + (p.address ? " · " + p.address : ""));
    else if (p.address) bits.push(p.address);
    if (load) bits.push(plural(p.orders, "pedido", "pedidos") + " · " + plural(p.parcels || 0, "bulto", "bultos"));
    else if (!p.missing && p.eta) bits.push("llegás tipo " + p.eta);
    var extra = "";
    if (!load && p.closed_text) extra += '<div class="rs-closed">' + h(p.closed_text) + "</div>";
    if (p.missing) extra += '<span class="pill rs-missing">Sin ubicación</span>';
    return '<li class="rs-row' + (p.missing ? " missing" : "") + '"><span class="rs-n">' + n + "</span>" +
      '<div class="rs-who"><b>' + h(p.name) + "</b>" + (bits.length ? '<span>' + h(bits.join(" · ")) + "</span>" : "") +
      extra + "</div></li>";
  }

  function listHtml(rows, load) {
    return '<ol class="rs-list">' + rows.map(function (p, i) { return rowHtml(p, i + 1, load); }).join("") + "</ol>";
  }

  function summaryHtml(d) {
    var parts = [];
    // «Ruta sugerida» phase 2: the order administración saved (models/ruta_plan.py)
    if (d.planned) parts.push('<div class="small rs-plan"><b>Orden armado por administración.</b></div>');
    if (d.stops.length) {
      parts.push('<div class="rs-big">' + h(km(d.km)) + " · " + h(d.minutes_text || (d.minutes + " min")) +
        " de manejo</div>");
      parts.push('<div class="small">' + h((d.origin ? d.origin + ". " : "") + "Con " + d.service_min +
        " min por parada, volvés al depósito tipo " + d.back + " (" + (d.total_text || "") + ").") + "</div>");
      if (d.closed) {
        parts.push('<div class="small rs-closed">' + h(plural(d.closed, "cliente te quedaría", "clientes te quedarían") +
          " con el local cerrado: no hubo un orden mejor sin dar mucha vuelta.") + "</div>");
      }
    }
    if (d.missing.length) {
      parts.push('<div class="small">' + h(plural(d.missing.length, "cliente sin ubicación va", "clientes sin ubicación van") +
        " al final: ubicalos vos.") + "</div>");
    }
    return '<div class="card rs-sum">' + parts.join("") + "</div>";
  }

  function actionsHtml(d) {
    var r = route(), out = "";
    if (S.used && undo && undo.routeId === r.id) {
      out += '<div class="banner ok rs-done"><span>Listo: tu lista quedó en este orden.</span>' +
        '<button class="link" data-a6="undo">Deshacer</button></div>';
    }
    if (departed()) {
      if (!S.used) out += '<button class="btn" data-a6="use">Usar este orden</button>';
    } else {
      out += '<div class="note">Todavía no saliste. Si cargás en el orden de «Cargar en este orden» (abajo), ' +
        "al salir tu lista queda en este mismo orden. Si cargás a tu manera, queda al revés de tu carga, como siempre.</div>";
    }
    if (d.maps_url) {
      out += '<a class="btn outline rs-maps" href="' + h(d.maps_url) + '" target="_blank" rel="noopener">' +
        "Ver las próximas paradas en Google Maps</a>";
    }
    return out;
  }

  function screenHtml() {
    var back = departed() ? ["#visitas", "‹ Mi lista"] : ["#carga", "‹ Control de carga"];
    var head = '<div class="head"><a class="back" href="' + back[0] + '">' + back[1] + "</a><h1>Ruta sugerida</h1>" +
      '<div class="sub">Una ayuda: tu lista no cambia si no querés.</div></div>' +
      '<div id="status">' + APP.statusBanner() + "</div>";
    var foot = '<a class="btn outline" href="' + back[0] + '">Volver a mi lista</a>';
    var body;
    var stale = S.data && S.key !== keyNow();
    if (!APP.online() && !S.data) {
      body = '<div class="card warn">La ruta sugerida necesita conexión. Tu lista sigue igual.</div>';
    } else if ((!S.data || stale) && !S.loading && !S.error && APP.online()) {
      fetchRoute();
      body = '<div class="card">Calculando la ruta por calle…</div>';
    } else if (S.loading) {
      body = '<div class="card">Calculando la ruta por calle…</div>';
    } else if (S.error) {
      body = '<div class="card warn">' + h(S.error) + "</div>" +
        (APP.online() ? '<button class="btn outline" data-a6="retry">Probar de nuevo</button>' : "");
    } else {
      var d = S.data, all = d.stops.concat(d.missing);
      if (!all.length) {
        body = '<div class="card">No te quedan visitas pendientes.</div>';
      } else {
        body = summaryHtml(d) + (stale ? '<div class="banner warn"><span>Tu lista cambió desde el cálculo.</span>' +
          '<button class="link" data-a6="retry">Recalcular</button></div>' : "") +
          actionsHtml(d) + "<h2 class=\"rs-h\">Orden sugerido</h2>" + listHtml(all, false) +
          '<details class="more rs-load"' + (departed() ? "" : " open") + "><summary>Cargar en este orden</summary>" +
          '<div class="more-body"><div class="note">Lo que se entrega último sube primero. Es solo una ayuda para ' +
          "pedir los pedidos en el depósito: el orden de carga lo decidís vos.</div>" +
          listHtml(all.slice().reverse(), true) + "</div></details>" +
          (APP.online() ? '<button class="link" data-a6="retry">Recalcular</button>' : "");
      }
    }
    return head + '<div class="body">' + body + foot + "</div>";
  }

  // ------------------------------------------------------------ hooks (chained over app5.js)

  var ext = window.RepartoExt || {};
  var prevView = ext.view, prevHome = ext.homeHtml;

  ext.view = function (part, id) {
    if (part === HASH && usable()) return screenHtml();
    return typeof prevView === "function" ? prevView(part, id) : null;
  };
  ext.homeHtml = function (part) {
    var base = typeof prevHome === "function" ? (prevHome(part) || "") : "";
    var l = local();
    // the visits list (after leaving) and «Control de carga» / «Iniciar ruta» (before)
    var here = part === "visitas" ? departed() : (!part && route() && l && !l.departed && !l.closed);
    var extra = "";
    try { extra = here ? entryHtml() : ""; } catch (err) { extra = ""; }
    return base + extra;
  };
  window.RepartoExt = ext;

  document.addEventListener("click", function (ev) {
    var el = ev.target.closest && ev.target.closest("[data-a6]");
    if (!el || el.disabled) return;
    ev.preventDefault();
    var a = el.getAttribute("data-a6");
    if (a === "use") useOrder();
    else if (a === "undo") undoOrder();
    else if (a === "retry") { S.data = null; S.error = ""; fetchRoute(); APP.rerender(); }
  });

  // opened again after a failure: ask again (app3.js already drew the screen)
  window.addEventListener("hashchange", function () {
    if (onScreen() && S.error && !S.loading) { S.error = ""; APP.rerender(); }
  });

  // for tests (tests/data/ruta_sugerida_v129_114.js)
  window.RepartoRuta = { state: function () { return S; }, undo: function () { return undo; },
                         useOrder: useOrder, undoOrder: undoOrder, entryHtml: entryHtml, screenHtml: screenHtml,
                         pendingIds: pendingIds, lastDoneId: lastDoneId };
  if (route()) APP.rerender();
})();
