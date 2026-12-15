// Runs the driver app (app3.js, app4.js, app5.js and app6.js) in a Node vm
// and prints the 19.0.1.129.114 «Ruta sugerida» checks as JSON:
// - without «Reparto v2» app6.js changes no screen;
// - with it, the visits list (unchanged otherwise, still draggable) gets the
//   «Ruta sugerida» card; #sugerida asks the server with the phone's
//   pending stops and draws km, minutes, the order and «Cargar en este
//   orden» (reversed);
// - «Usar este orden» reorders through app5.js (sent to /reparto/api/order),
//   «Deshacer» puts the previous order back;
// - the server failing, or no signal: a message, the list never changes;
// - before leaving: no «Usar este orden», the card is on «Control de carga».
// Used by tests/test_v129_114_ruta_sugerida.py.
//   node ruta_sugerida_v129_114.js <module root>
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const root = process.argv[2];
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const app4 = read("static/src/reparto/app4.js");
const app5 = read("static/src/reparto/app5.js");
const app6 = read("static/src/reparto/app6.js");

function instrument(src) {
  const MARK = "  // --------------------------------------------------------------- start";
  if (!src.includes(MARK)) throw new Error("start mark not found");
  const BOOT = "\n  boot();\n";
  if (!src.includes(BOOT)) throw new Error("boot call not found");
  src = src.replace(MARK, [
    "  var ST = globalThis.__store, cp = function (v) { return v === undefined ? undefined : JSON.parse(JSON.stringify(v)); };",
    "  kvGet = function (k) { return Promise.resolve(cp(ST.kv.get(k))); };",
    "  kvSet = function (k, v) { ST.kv.set(k, cp(v)); return Promise.resolve(); };",
    "  kvDel = function (k) { ST.kv.delete(k); return Promise.resolve(); };",
    "  kvKeys = function () { return Promise.resolve(Array.from(ST.kv.keys())); };",
    "  outboxAll = function () { return Promise.resolve(Array.from(ST.outbox.values()).map(cp)); };",
    "  outboxPut = function (ev) { ST.outbox.set(ev.uuid, cp(ev)); return Promise.resolve(); };",
    "  outboxDel = function (id) { ST.outbox.delete(id); return Promise.resolve(); };",
  ].join("\n") + "\n" + MARK);
  return src.replace(BOOT, [
    "",
    "  globalThis.__T = { S: S, boot: boot, download: download, render: render, stopById: stopById };",
    "",
  ].join("\n"));
}
const app3 = instrument(read("static/src/reparto/app3.js"));

const elements = {};
function element(id) {
  if (!elements[id]) elements[id] = { id: id, innerHTML: "", textContent: "", hidden: true, className: "", value: "" };
  return elements[id];
}
const listeners = {};
const winListeners = {};
const body = { attrs: {}, getAttribute(name) { return this.attrs[name] || null; }, appendChild() {} };
const server = { calls: [], route: null, ruta: null, order: null };
function respond(status, data) {
  return Promise.resolve({
    ok: status < 400, status: status, redirected: false,
    headers: { get: () => "application/json" },
    json: () => Promise.resolve(JSON.parse(JSON.stringify(data))),
  });
}
function fakeFetch(url, options) {
  const call = { url: url, body: options && options.body ? JSON.parse(options.body) : null };
  server.calls.push(call);
  if (url.indexOf("/reparto/api/route") === 0) return respond(200, server.route(url));
  if (url.indexOf("/reparto/api/home") === 0) return respond(200, { ok: true, v2: true, user_id: 7, receipts: [],
                                                                    charges: [], stale_routes: [] });
  if (url.indexOf("/reparto/api/ruta_sugerida") === 0) {
    if (!server.ruta) return Promise.reject(new TypeError("offline"));
    return respond(200, server.ruta(call.body));
  }
  if (url.indexOf("/reparto/api/order") === 0) {
    const out = server.order ? server.order(call.body) : { data: { ok: true } };
    return respond(200, out.data);
  }
  if (url.indexOf("/reparto/api/sync") === 0) {
    return respond(200, { results: call.body.events.map((e) => ({ uuid: e.uuid, status: "ok" })) });
  }
  return Promise.reject(new TypeError("offline"));
}
const noop = () => {};
const ctx = {
  console, Intl, Promise, Math, JSON, Date, encodeURIComponent, Array, Object, Number, String, URL, isNaN,
  navigator: { onLine: true },
  crypto: require("crypto").webcrypto,
  window: { addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); }, open: noop, scrollTo: noop },
  document: {
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
    getElementById: element, createElement: () => element("new"), body: body,
    querySelector: () => null, visibilityState: "hidden", activeElement: null,
  },
  setInterval: noop, setTimeout: noop, clearTimeout: noop, location: { hash: "" },
  indexedDB: {}, fetch: fakeFetch,
};
ctx.globalThis = ctx;
ctx.self = ctx;
vm.createContext(ctx);
vm.runInContext(read("static/src/reparto/claim.js"), ctx);
ctx.window.DistriClaim = ctx.DistriClaim;

function freshApp(opts) {
  opts = opts || {};
  ctx.__store = { kv: new Map(Object.entries({ uid: 7 })), outbox: new Map() };
  body.attrs = { "data-uid": "7" };
  server.calls = [];
  ctx.location.hash = "";
  ctx.window.RepartoExt = undefined;
  ctx.window.RepartoApp = undefined;
  ctx.window.RepartoV2 = undefined;
  ctx.window.RepartoRuta = undefined;
  for (const k of Object.keys(listeners)) delete listeners[k];
  for (const k of Object.keys(winListeners)) delete winListeners[k];
  vm.runInContext(app3, ctx);
  const T = ctx.__T;
  vm.runInContext(app4, ctx);
  vm.runInContext(app5, ctx);
  if (opts.app6 !== false) vm.runInContext(app6, ctx);
  return T;
}
const flush = async () => { for (let i = 0; i < 40; i++) await new Promise((r) => setImmediate(r)); };
function tap6(a) {
  const attrs = { "data-a6": a };
  const e = { disabled: false, getAttribute: (n) => (attrs[n] === undefined ? null : attrs[n]) };
  e.closest = (sel) => (sel === "[data-a6]" ? e : null);
  (listeners.click || []).forEach((fn) => fn({ type: "click", target: e, preventDefault: noop }));
}
const screen = (T, hash) => { ctx.location.hash = hash; T.render(); return element("app").innerHTML; };
const ids = (T) => T.S.route.stops.map((s) => s.id);

const stop = (id, extra) => Object.assign({ id: id, seq: 1, order_id: id, order: "S" + id, document: "Factura " + id,
  state: "pending", delivery_state: "pending", loaded: true, partner_id: 9, commercial_partner_id: 9,
  shipping_partner_id: 9, name: "KIOSCO " + id, town: "Neuquén", address: "Calle " + id, parcels: 2, zone: "",
  parcel: null, lines: [{ id: 1, product: "Producto", qty: 10, uom: "u", unit_price: 100 }],
  order_amount: 1000, previous_debt: 0, paid_elsewhere: 0, retained: "", code_locked: false,
  code_tries_left: 5, code_attempts_recorded: 0, code_salt: "s", code_hash: "h", whatsapp: "",
  whatsapp_confirmed: false, account: true, customer: {}, notice: null, comment: "", depot_note: "",
  red: null, visit: null, payments: [], payments_due: 1000, payments_paid: false, v2_due: 1000, v2_exempt: false }, extra || {});
const R = { v2: true, state: "on_route" };
function routeOf() {
  const r = { id: 60, name: "Ruta 60", date: "2026-12-13", trip: "1", state: R.state, zones: "Centro",
    stops: [stop(801), stop(802), stop(803), stop(804)], left: [], expenses: [], receipts: [], rejections: [] };
  if (R.v2) r.reparto_v2 = true;
  return r;
}
const row = (id, eta, extra) => Object.assign({ stop_ids: [id], name: "KIOSCO " + id, address: "Calle " + id,
  eton: false, orders: 1, parcels: 2, hours: "", eta: eta, closed: false, closed_text: "" }, extra || {});
function answer(body) {
  return { ok: true, km: 12.4, minutes: 38, total_minutes: 74, minutes_text: "38 min", total_text: "1 h 14 min",
    back: "11:14", start: "10:00", closed: 1, service_min: 9, penalty_min: 15, origin: "Sale del depósito",
    maps_url: "https://www.google.com/maps/dir/?api=1&destination=1,1",
    stops: [row(803, "10:06"), row(801, "10:20", { closed: true, closed_text: "Llega con el local cerrado (abre 18:00)" }),
            row(804, "10:41")],
    missing: [row(802, "", { missing: true })],
    order: [803, 801, 804, 802], _asked: body };
}

(async () => {
  const out = {};
  server.route = () => ({ ok: true, user: "Simón", user_id: 7, routes: [], route: routeOf() });

  // ---- 1. without «Reparto v2»: app6.js changes no screen
  R.v2 = false;
  let T = freshApp({ app6: false });
  T.boot(); await flush();
  const without = screen(T, "#visitas") + screen(T, "#sugerida");
  T = freshApp();
  T.boot(); await flush();
  out.flagOffSame = without === screen(T, "#visitas") + screen(T, "#sugerida");

  // ---- 2. with it: the card on the list, which is still the driver's
  R.v2 = true;
  server.ruta = answer;
  let posted = [];
  server.order = (b) => { posted.push(b.stop_ids); return { data: { ok: true } }; };
  T = freshApp();
  T.boot(); await flush();
  const list = screen(T, "#visitas");
  out.card = list.indexOf('href="#sugerida"') >= 0 && list.indexOf("Ruta sugerida") >= 0;
  out.listStillDraggable = (list.match(/data-drag="\d+"/g) || []).length === 4;
  out.listOrderUntouched = ids(T).join(",") === "801,802,803,804";

  // ---- 3. the screen
  const first = screen(T, "#sugerida");
  out.loading = first.indexOf("Calculando") >= 0;
  await flush();
  const asked = server.calls.filter((c) => c.url.indexOf("/reparto/api/ruta_sugerida") === 0);
  out.askedOnce = asked.length === 1;
  out.askedPending = asked[0] && asked[0].body.pending_ids.slice().sort().join(",") === "801,802,803,804" &&
    asked[0].body.route_id === 60;
  const shown = screen(T, "#sugerida");
  const at = (txt, from) => shown.indexOf(txt, from || 0);
  out.screen = {
    summary: at("12,4 km · 38 min de manejo") >= 0 && at("volvés al depósito tipo 11:14") >= 0,
    order: at("KIOSCO 803") < at("KIOSCO 801") && at("KIOSCO 801") < at("KIOSCO 804") && at("KIOSCO 804") < at("KIOSCO 802"),
    closed: at("Llega con el local cerrado (abre 18:00)") >= 0,
    missing: at("Sin ubicación") >= 0,
    use: at('data-a6="use"') >= 0,
    back: at("Volver a mi lista") >= 0 && at('href="#visitas"') >= 0,
    maps: at("Ver las próximas paradas en Google Maps") >= 0,
  };
  const load = shown.slice(at("Cargar en este orden"));
  out.loadReversed = load.indexOf("KIOSCO 802") < load.indexOf("KIOSCO 804") &&
    load.indexOf("KIOSCO 804") < load.indexOf("KIOSCO 801") && load.indexOf("KIOSCO 801") < load.indexOf("KIOSCO 803");
  out.notAppliedYet = ids(T).join(",") === "801,802,803,804" && posted.length === 0;

  // ---- 4. «Usar este orden», then «Deshacer»
  tap6("use");
  out.usedOrder = ids(T).join(",");
  ctx.window.RepartoV2.postOrder(); await flush();
  out.usedPosted = (posted[posted.length - 1] || []).join(",");
  const afterUse = screen(T, "#sugerida");
  out.usedBanner = afterUse.indexOf("tu lista quedó en este orden") >= 0 && afterUse.indexOf('data-a6="undo"') >= 0 &&
    afterUse.indexOf('data-a6="use"') < 0;
  out.notRefetchedByReorder = server.calls.filter((c) => c.url.indexOf("/reparto/api/ruta_sugerida") === 0).length === 1;
  out.listUndo = screen(T, "#visitas").indexOf('data-a6="undo"') >= 0;
  tap6("undo");
  out.undoneOrder = ids(T).join(",");
  ctx.window.RepartoV2.postOrder(); await flush();
  out.undonePosted = (posted[posted.length - 1] || []).join(",");

  // ---- 5. the server fails, or no signal
  server.ruta = () => ({ ok: false, error: "No se pudo calcular la ruta sugerida ahora (el servidor de mapas no responde)." });
  tap6("retry"); await flush();
  const failed = screen(T, "#sugerida");
  out.failMessage = failed.indexOf("el servidor de mapas no responde") >= 0 && failed.indexOf('data-a6="retry"') >= 0;
  out.failListSame = ids(T).join(",") === "801,802,803,804";
  server.ruta = null; // the network itself fails
  tap6("retry"); await flush();
  out.networkFail = screen(T, "#sugerida").indexOf("Tu lista sigue igual") >= 0;
  T = freshApp();
  T.boot(); await flush();
  T.S.online = false;
  const offList = screen(T, "#visitas");
  out.offlineCard = offList.indexOf("Necesita conexión") >= 0 && offList.indexOf('href="#sugerida"') < 0;
  out.offlineScreen = screen(T, "#sugerida").indexOf("necesita conexión") >= 0;
  out.offlineNoCall = server.calls.filter((c) => c.url.indexOf("/reparto/api/ruta_sugerida") === 0).length === 0;

  // ---- 6. before leaving
  server.ruta = answer;
  R.state = "draft";
  T = freshApp();
  T.boot(); await flush();
  const loadScreen = screen(T, "#carga");
  out.beforeCard = loadScreen.indexOf('href="#sugerida"') >= 0;
  screen(T, "#sugerida"); await flush();
  const before = screen(T, "#sugerida");
  out.beforeNoUse = before.indexOf('data-a6="use"') < 0 && before.indexOf("Todavía no saliste") >= 0 &&
    before.indexOf('<details class="more rs-load" open>') >= 0 && before.indexOf('href="#carga"') >= 0;

  process.stdout.write(JSON.stringify(out));
})().catch((err) => { process.stderr.write(String(err && err.stack || err)); process.exit(1); });
