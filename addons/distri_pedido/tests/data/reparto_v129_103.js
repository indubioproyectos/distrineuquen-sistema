// Runs the driver app (static/src/reparto/app3.js, app4.js and app5.js) in a
// Node vm and prints the 19.0.1.129.103 checks as JSON: a visit already saved
// that is opened and saved again («Reparto v2»). The route downloaded again
// carries `v2_due` as it was before the visit, so «Le toca pagar» takes the
// returns off once; the cash and the transfer of the saved visit stay as
// they were when the block «¿Devolvió algo?» changes; taking the transfer
// out is said in the confirmation; a visit never saved works as before.
// The kit is the one of reparto_v129_28.js (kept identical).
// Used by tests/test_v129_103_visitas_reabiertas.py.
//   node reparto_v129_103.js <module root>
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const root = process.argv[2];
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const app4 = read("static/src/reparto/app4.js");
const app5 = read("static/src/reparto/app5.js");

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
    "  globalThis.__T = { S: S, boot: boot, download: download, syncNow: syncNow, ACTIONS: ACTIONS,",
    "    render: render, stopById: stopById, viewVisit: viewVisit, viewVisits: viewVisits,",
    "    viewEmpty: viewEmpty, viewClosed: viewClosed, viewClose: viewClose, money: money,",
    "    draft: function () { return draft; }, confirm: function () { return confirmState; } };",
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
const body = { attrs: {}, getAttribute(name) { return this.attrs[name] || null; }, appendChild() {} };
const server = { calls: [], route: null, home: null, order: null };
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
  if (url.indexOf("/reparto/api/home") === 0) {
    if (!server.home) return respond(404, { ok: false });
    return respond(200, server.home());
  }
  if (url.indexOf("/reparto/api/order") === 0) {
    const out = server.order ? server.order(call.body) : { status: 404, data: { ok: false } };
    return respond(out.status || 200, out.data);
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
  window: { addEventListener: noop, open: noop, scrollTo: noop },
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
  ctx.__store = { kv: new Map(Object.entries(opts.kv || { uid: 7 })),
                  outbox: new Map((opts.outbox || []).map((e) => [e.uuid, e])) };
  body.attrs = { "data-uid": "7" };
  server.calls = [];
  ctx.location.hash = "";
  ctx.window.RepartoExt = undefined;
  ctx.window.RepartoApp = undefined;
  ctx.window.RepartoV2 = undefined;
  for (const k of Object.keys(listeners)) delete listeners[k];
  vm.runInContext(app3, ctx);
  const T = ctx.__T;
  T.withApp4 = !opts.noApp4;
  if (!opts.noApp4) vm.runInContext(app4, ctx);
  if (opts.app5) vm.runInContext(app5, ctx);
  return T;
}
const flush = async () => { for (let i = 0; i < 40; i++) await new Promise((r) => setImmediate(r)); };
function fire(type, target) {
  (listeners[type] || []).forEach((fn) => fn({ type: type, target: target, preventDefault: noop }));
}
function el(attrs, value) {
  const e = { value: value || "", tagName: "BUTTON", disabled: false,
    getAttribute(n) { return attrs[n] === undefined ? null : String(attrs[n]); } };
  e.closest = (sel) => {
    const m = /^\[([\w-]+)\]$/.exec(sel);
    return m && attrs[m[1]] !== undefined ? e : null;
  };
  return e;
}
const tap5 = (a, v, extra) => fire("click", el(Object.assign({ "data-a5": a, "data-v": v || "" }, extra || {})));
const tap3 = (a, v) => fire("click", el({ "data-a": a, "data-v": v || "" }));
const type = (f, value) => fire("input", el({ "data-f": f }, value));
const screen = (T, hash) => { ctx.location.hash = hash; T.render(); return element("app").innerHTML; };
const lastVisit = () => {
  const sent = server.calls.filter((c) => c.url.indexOf("/sync") >= 0)
    .map((c) => c.body.events).reduce((a, b) => a.concat(b), []).filter((e) => e.type === "visit");
  return sent.length ? sent[sent.length - 1].payload : null;
};

const stop = (id, extra) => Object.assign({ id: id, seq: 1, order_id: id, order: "S" + id, document: "Factura " + id,
  state: "pending", delivery_state: "pending", loaded: true, partner_id: 9, commercial_partner_id: 9,
  shipping_partner_id: 9, name: "KIOSCO " + id, town: "Centenario", address: "Calle " + id, parcels: 2, zone: "",
  parcel: null, lines: [{ id: 1, product: "Producto", qty: 10, uom: "u", unit_price: 100 }],
  order_amount: 1000, previous_debt: 0, paid_elsewhere: 0, retained: "", code_locked: false,
  code_tries_left: 5, code_attempts_recorded: 0, code_salt: "s", code_hash: "h", whatsapp: "299 5000111",
  whatsapp_confirmed: false, account: true, customer: {}, notice: null, comment: "", depot_note: "",
  red: null, visit: null, payments: [], payments_due: 1000, payments_paid: false }, extra || {});

(async () => {
  const out = {};
  // what the server answers: the order is 1.000 (10 × 100)
  const srv = { stop: {} };
  const routeOf = () => {
    const s = stop(801, Object.assign({ v2_due: 1000, v2_exempt: false }, srv.stop));
    return { id: 60, name: "Ruta 60", date: "2026-12-01", trip: "1", state: "on_route", zones: "Centro",
             stops: [s], left: [], expenses: [], receipts: [], rejections: [], reparto_v2: true };
  };
  const pick = { id: 60, name: "Ruta 60", state: "on_route", state_label: "En reparto", title: "Viaje 1", detail: "01/12" };
  server.route = () => ({ ok: true, user: "Simón", user_id: 7, routes: [pick], route: routeOf() });
  server.home = () => ({ ok: true, v2: true, user_id: 7, receipts: [], charges: [], stale_routes: [] });
  const in5 = (f, value) => fire("input", el({ "data-f5": f }, value));
  const add = () => { element("toast").textContent = ""; tap5("nc-add"); return element("toast").textContent; };
  const addReturn = (qty, reason) => {
    tap5("nc-open"); tap5("nc-kind", "devolucion"); in5("nc-line", "1"); in5("nc-qty", String(qty));
    in5("nc-note", reason);
    return add();
  };
  const money = (p) => ({ cash: p.cash, transfer: p.transfer, amount: p.transfer_amount, receipt: p.receipt_answer,
                          returns: (p.returns || []).map((r) => [r.line_id, r.qty]),
                          no_payment: p.no_payment, already_paid: p.already_paid });
  const confirmText = (T) => (T.confirm() || {}).text || "";

  // ---- first save: returns 2 (200), cash 300, transfer 500 «lo manda después»
  let T = freshApp({ app5: true });
  T.boot(); await flush();
  let V = ctx.window.RepartoV2;
  screen(T, "#visita/801");
  tap5("deliv", "ret");
  tap5("nc-kind", "devolucion"); in5("nc-line", "1"); in5("nc-qty", "2"); in5("nc-note", "Vencido");
  out.firstAdd = add();
  tap5("pay", "mixed");
  type("cash", "300");
  tap3("rcpt", "not_yet");
  out.firstDue = V.dueOf(T.stopById(801), T.draft());
  tap5("save");
  out.firstConfirm = confirmText(T);
  tap3("confirm-yes");
  await flush();
  const p1 = lastVisit() || {};
  out.first = money(p1);

  // ---- the route comes again (reopened): the order reads paid by this very
  // visit and `v2_due` is what was due before it (129.103 server)
  const serverVisit = { visit_uuid: p1.visit_uuid, captured_at: "2026-12-01 22:28:16", outcome: "delivered",
    reason: "", returns_answer: "yes", returns: p1.returns, code_ok: false, without_code: true, cash: 300,
    transfer: "yes", transfer_amount: 500, receipt_answer: "not_yet", red_ok: false, no_payment: false,
    already_paid: false, comment: "", synced: true, receipt_photo: false, credits: [] };
  srv.stop = { state: "paid", delivery_state: "delivered_no_code", visit: serverVisit, v2_due: 1000,
               payments_due: 0, payments_paid: true, payments_paid_how: "Efectivo · 01/12" };
  await T.download(false); await flush();
  let v = screen(T, "#visita/801");
  out.reopened = {
    due: V.dueOf(T.stopById(801), T.draft()),
    // the card says what the visit had to collect, not «Ya está pagado $ 0»
    card: v.indexOf('<div class="card v2due"><div class="small muted">Le toca pagar</div>' +
                    '<div class="v2amount">$ 800</div>') >= 0 && v.indexOf("Pedido $ 1.000 · devolución − $ 200") >= 0,
    mixed: /class="opt on" data-a5="pay" data-v="mixed"/.test(v),
    short: V.shortOf(T.stopById(801), T.draft()),
    noHint: v.indexOf("v2short") < 0,
  };
  tap5("save");
  out.resaveConfirm = confirmText(T);
  tap3("confirm-yes");
  await flush();
  const p2 = lastVisit() || {};
  out.resave = money(p2);
  out.sameVisit = p2.visit_uuid === p1.visit_uuid &&
    JSON.stringify(p2.returns.map((r) => r.uuid)) === JSON.stringify(p1.returns.map((r) => r.uuid));

  // ---- a phone that lost the visit restores it from the server (the
  // transfer with its photo already at the company) and saves again
  T = freshApp({ app5: true });
  srv.stop.visit = Object.assign({}, serverVisit, { receipt_answer: "photo", receipt_photo: true });
  T.boot(); await flush();
  V = ctx.window.RepartoV2;
  v = screen(T, "#visita/801");
  out.restored = { due: V.dueOf(T.stopById(801), T.draft()), photoReady: v.indexOf("Foto lista") >= 0 };
  tap5("save");
  tap3("confirm-yes");
  await flush();
  const p3 = lastVisit() || {};
  out.restoredSave = money(p3);
  out.restoredSameVisit = p3.visit_uuid === p1.visit_uuid;

  // ---- the block changes on the saved visit: the money stays as saved
  screen(T, "#visita/801");
  out.secondReturn = addReturn(1, "Roto");
  v = screen(T, "#visita/801");
  out.afterAdd = { due: V.dueOf(T.stopById(801), T.draft()), cash: T.draft().cash,
                   amount: T.draft().transfer_amount, transfer: T.draft().transfer,
                   over: v.indexOf("Son $ 100 más de lo que le toca pagar") >= 0 };
  tap5("ret-del", "1");
  tap5("ret-del", "0");
  tap5("deliv", "all");
  out.afterDel = { due: V.dueOf(T.stopById(801), T.draft()), cash: T.draft().cash,
                   amount: T.draft().transfer_amount, transfer: T.draft().transfer,
                   receipt: T.draft().receipt_answer };

  // ---- taking the transfer out is the driver's own tap, and it is said
  tap5("pay", "cash");
  out.droppedInfo = V.droppedTransfer(T.stopById(801), T.draft());
  tap5("save");
  out.dropConfirm = confirmText(T);
  tap3("confirm-no");
  // «Mixto» again: nothing dropped, no warning
  tap5("pay", "mixed");
  type("cash", "300");
  tap3("rcpt", "not_yet");
  tap5("save");
  out.keptConfirm = confirmText(T);
  tap3("confirm-no");

  // ---- a server before 129.103 (the residual of now, the visit's money and
  // return already off): what the phone showed on route 193, the witness
  srv.stop = { state: "paid", delivery_state: "delivered_no_code", visit: serverVisit, v2_due: 0,
               payments_due: 0, payments_paid: true };
  T = freshApp({ app5: true });
  T.boot(); await flush();
  V = ctx.window.RepartoV2;
  screen(T, "#visita/801");
  out.oldServerDue = V.dueOf(T.stopById(801), T.draft());

  // ---- a visit never saved: the amounts follow what is due, as before
  srv.stop = {};
  T = freshApp({ app5: true });
  T.boot(); await flush();
  V = ctx.window.RepartoV2;
  screen(T, "#visita/801");
  tap5("pay", "cash");
  const cash0 = T.draft().cash;
  tap5("deliv", "ret");
  tap5("nc-kind", "devolucion"); in5("nc-line", "1"); in5("nc-qty", "2"); in5("nc-note", "Vencido");
  add();
  const cash1 = T.draft().cash;
  tap5("ret-del", "0");
  const cash2 = T.draft().cash;
  tap5("deliv", "all");
  tap5("save");
  out.fresh = { cash: [cash0, cash1, cash2], confirm: confirmText(T) };
  tap3("confirm-yes");
  await flush();
  out.freshSave = money(lastVisit() || {});
  // a paid order never visited still reads «Ya está pagado»
  srv.stop = { v2_due: 0, payments_due: 0, payments_paid: true };
  T = freshApp({ app5: true });
  T.boot(); await flush();
  v = screen(T, "#visita/801");
  out.paidNeverVisited = v.indexOf('<div class="card v2due paid"><div class="small muted">Ya está pagado</div>') >= 0;
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
