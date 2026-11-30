// Runs the driver app (static/src/reparto/app3.js, app4.js and app5.js) in a
// Node vm and prints the 19.0.1.129.79 «Nota de crédito del repartidor»
// checks as JSON: with the flag off nothing changes on the visit and its
// payload has no «credits»; with «Reparto v2» on, the visit screen makes
// credit notes inside the one «¿Devolvió algo?» block (owner, 30/11/2026: a
// «Devolución» of the order is the visit's return, the rest are credit notes),
// refuses
// the incomplete ones, lowers «Le toca pagar» and sends them in the visit.
// The kit is the one of reparto_v129_28.js (lines 19-157, kept identical).
// Used by tests/test_v129_79_nc_repartidor.py.
//   node reparto_v129_79.js <module root>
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
  const V2 = { on: false };
  const routeOf = (v2) => {
    const s = stop(801, { credit_lines: [{ id: 77, product: "Yerba", qty: 5, unit_price: 200, order: "S700" }] });
    if (v2) { s.v2_due = 1000; s.v2_exempt = false; }
    const r = { id: 60, name: "Ruta 60", date: "2026-11-25", trip: "1", state: "on_route", zones: "Centro",
                stops: [s], left: [], expenses: [], receipts: [], rejections: [] };
    if (v2) r.reparto_v2 = true;
    return r;
  };
  const pick = { id: 60, name: "Ruta 60", state: "on_route", state_label: "En reparto", title: "Viaje 1", detail: "25/11" };
  server.route = () => ({ ok: true, user: "Simón", user_id: 7, routes: [pick], route: routeOf(V2.on) });
  server.home = () => ({ ok: true, v2: V2.on, user_id: 7, receipts: [], charges: [], stale_routes: [] });

  // ---- flag off: the same visit and no «credits» in its payload
  let base = freshApp({});
  base.boot(); await flush();
  const without = screen(base, "#visita/801");
  let T = freshApp({ app5: true });
  T.boot(); await flush();
  const withApp5 = screen(T, "#visita/801");
  T.ACTIONS["ret-none"]();
  T.ACTIONS["no-code"](null, T.stopById(801));
  T.draft().cash = 1000;
  T.ACTIONS.save(null, T.stopById(801));
  await flush();
  const p0 = lastVisit() || {};
  out.flagOffSame = without === withApp5 && withApp5.indexOf("Nota de crédito") < 0 && p0.cash === 1000 &&
    !("credits" in p0);

  // ---- flag on: ONE block, «¿Devolvió algo?» (owner, 30/11/2026)
  V2.on = true;
  T = freshApp({ app5: true });
  T.boot(); await flush();
  const V = ctx.window.RepartoV2;
  const S801 = () => T.stopById(801);
  let v = screen(T, "#visita/801");
  out.screen = { oneBlock: v.indexOf(">Nota de crédito<") < 0 && v.indexOf("Hacer una nota de crédito") < 0 &&
                 v.indexOf("¿Devolvió algo?") >= 0 };
  out.due = { before: V.dueOf(S801(), T.draft()) };
  const refusals = [];
  const add = () => { element("toast").textContent = ""; tap5("nc-add"); return element("toast").textContent; };
  const in5 = (f, value) => fire("input", el({ "data-f5": f }, value));
  tap5("deliv", "ret");
  v = screen(T, "#visita/801");
  out.screen.kinds = ["Devolución", "Rotura", "Error de precio", "Otro"].every((k) => v.indexOf(">" + k + "<") >= 0);
  out.screen.oldFormGone = v.indexOf("Agregar devolución") < 0 && v.indexOf('data-f="ret-line"') < 0;
  refusals.push(add());
  tap5("nc-kind", "otro");
  refusals.push(add());
  tap5("nc-kind", "rotura");
  v = screen(T, "#visita/801");
  // only this order's products; «Es de otra compra» opens the earlier ones
  out.screen.orderOnly = v.indexOf(">Producto (10)<") >= 0 && v.indexOf("Yerba") < 0 &&
    v.indexOf("Es de otra compra") >= 0;
  tap5("nc-other");
  v = screen(T, "#visita/801");
  out.screen.otherOpens = v.indexOf("Yerba · S700") >= 0 && v.indexOf(">Producto (10)<") < 0;
  tap5("nc-other");
  in5("nc-line", "1");
  in5("nc-qty", "1");
  out.screen.amountFollows = T.draft().nc.amount === 100;
  in5("nc-amount", "150");
  refusals.push(add());
  out.refusals = refusals;
  in5("nc-amount", "100");
  out.screen.added = add() === "" && T.draft().credits.length === 1 && !T.draft().nc;
  out.due.rotura = V.dueOf(S801(), T.draft());
  // «Devolución» of this order: the visit's return, as before
  tap5("nc-open");
  tap5("nc-kind", "devolucion");
  in5("nc-line", "1");
  in5("nc-qty", "2");
  refusals.push(add());
  in5("nc-note", "Vencido");
  out.screen.returnAdded = add() === "" && T.draft().returns.length === 1 && T.draft().credits.length === 1;
  out.due.devolucion = V.dueOf(S801(), T.draft());
  // «Devolución» of an earlier sale: a credit note (DEV when confirmed)
  tap5("nc-open");
  tap5("nc-kind", "devolucion");
  tap5("nc-other");
  in5("nc-line", "77");
  in5("nc-qty", "1");
  in5("nc-note", "No lo pidió");
  out.screen.earlierAdded = add() === "" && T.draft().credits.length === 2;
  out.due.earlier = V.dueOf(S801(), T.draft());
  tap5("nc-open");
  tap5("nc-kind", "otro");
  in5("nc-amount", "250");
  in5("nc-note", "bonificación");
  out.screen.addedOther = add() === "";
  out.due.otro = V.dueOf(S801(), T.draft());
  v = screen(T, "#visita/801");
  out.screen.dueCard = v.indexOf("devolución − $ 200") >= 0 && v.indexOf("nota de crédito − $ 550") >= 0 &&
    v.indexOf("$ 250") >= 0;
  out.screen.listed = v.indexOf("Motivo: Vencido") >= 0 && v.indexOf("Venta S700") >= 0;
  out.screen.removable = (v.match(/data-a5="nc-del"/g) || []).length === 3;
  tap5("pay", "cash");
  out.cash = T.draft().cash;
  tap5("save");
  out.screen.confirmText = ((T.confirm() || {}).text || "").indexOf("nota de crédito − $ 550 (a confirmar)") >= 0;
  tap3("confirm-yes");
  await flush();
  const p1 = lastVisit() || {};
  out.payload = (p1.credits || []).map((c) => ({ kind: c.kind, line_id: c.line_id, qty: c.qty, amount: c.amount,
                                                note: c.note }));
  out.returns = { answer: p1.returns_answer,
                  items: (p1.returns || []).map((r) => [r.line_id, r.qty, r.reason]) };
  const uuids = (p1.credits || []).map((c) => c.uuid);
  out.uuids = uuids.length === 3 && new Set(uuids).size === 3 && uuids.every((u) => /^[0-9a-f-]{36}$/.test(u));
  // reopened: «Sí» stays; «No» drops it all; only credit notes send «none»
  v = screen(T, "#visita/801");
  out.reopen = { yes: /class="opt on" data-a5="deliv" data-v="ret">Sí<\/button>/.test(v),
                 items: T.draft().returns.length + T.draft().credits.length };
  tap5("deliv", "all");
  out.reopen.noClears = T.draft().returns.length + T.draft().credits.length;
  tap5("deliv", "ret");
  tap5("nc-kind", "precio");
  in5("nc-amount", "100");
  in5("nc-note", "cobró de más");
  out.reopen.kindOpens = add() === "";
  tap5("pay", "cash");
  tap5("save");
  tap3("confirm-yes");
  await flush();
  const p2 = lastVisit() || {};
  out.onlyCredits = { answer: p2.returns_answer, returns: (p2.returns || []).length,
                      credits: (p2.credits || []).map((c) => c.kind), cash: p2.cash };
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
