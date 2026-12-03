// Runs the driver app (static/src/reparto/app3.js, app4.js and app5.js) in a
// Node vm and prints the 19.0.1.129.105 checks as JSON («Ubicaciones», «Cómo
// llegar»): the visits list without stop numbers and with one «Cómo llegar»
// button per row coloured by the state of the location (the row a <div> with
// two links), the band inside the stop, the visit being typed kept on the
// phone when the app is killed, and the screen restored when it is opened
// again from the icon. The kit is the one of reparto_v129_103.js, plus a fake
// localStorage. Used by tests/test_v129_105_ubicaciones.py.
//   node reparto_v129_105.js <module root>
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
  setInterval: noop, setTimeout: noop, clearTimeout: noop,
  location: { hash: "", replace(h) { this.hash = h; } },
  localStorage: { m: new Map(), getItem(k) { return this.m.has(k) ? this.m.get(k) : null; },
                  setItem(k, v) { this.m.set(k, String(v)); } },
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


const NAV = (lat, lng) => "https://www.google.com/maps/dir/?api=1&destination=" + lat.toFixed(6) + "," +
  lng.toFixed(6) + "&travelmode=driving&dir_action=navigate";
const PIN = (lat, lng) => "https://www.google.com/maps/search/?api=1&query=" + lat.toFixed(6) + "," + lng.toFixed(6);
const LOC = {
  801: { estado: "confirmada", lat: -38.9516, lng: -68.0591 },
  802: { estado: "a_confirmar", lat: -38.9526, lng: -68.0601 },
  803: { estado: "dudosa", lat: -38.9536, lng: -68.0611 },
  804: { estado: "sin_ubicacion", lat: null, lng: null },
};
function locationOf(id) {
  const l = LOC[id];
  return { estado: l.estado, lat: l.lat, lng: l.lng, nav: l.lat === null ? "" : NAV(l.lat, l.lng),
           map: l.lat === null ? "" : PIN(l.lat, l.lng),
           search: "https://www.google.com/maps/search/?api=1&query=Calle%20" + id };
}
// the <a> nesting depth never goes over 1
function nested(html) {
  const re = /<a[\s>]|<\/a>/g;
  let depth = 0, max = 0, m;
  while ((m = re.exec(html))) { depth += m[0] === "</a>" ? -1 : 1; max = Math.max(max, depth); }
  return max > 1;
}

(async () => {
  const out = {};
  const routeOf = () => ({
    id: 60, name: "Ruta 60", date: "2026-12-03", trip: "1", state: "on_route", zones: "Centro",
    stops: [801, 802, 803, 804].map((id, i) => stop(id, { seq: i + 1, v2_due: 1000, v2_exempt: false,
                                                           location: locationOf(id) })),
    left: [], expenses: [], receipts: [], rejections: [], reparto_v2: true });
  const pick = { id: 60, name: "Ruta 60", state: "on_route", state_label: "En reparto", title: "Viaje 1", detail: "03/12" };
  server.route = () => ({ ok: true, user: "Simón", user_id: 7, routes: [pick], route: routeOf() });
  server.home = () => ({ ok: true, v2: true, user_id: 7, receipts: [], charges: [], stale_routes: [] });

  let T = freshApp({ app5: true });
  T.boot(); await flush();
  T.S.local.departed = true;

  // ---- the visits list
  const list = screen(T, "#visitas");
  const nav = {};
  list.split('class="visit-main" href="#visita/').slice(1).forEach((chunk) => {
    const id = chunk.slice(0, 3);
    const m = /class="nav ([a-z_]+)"/.exec(chunk);
    nav[id] = m ? m[1] : null;
  });
  const href = /<a class="nav confirmada" href="([^"]+)"/.exec(list);
  out.list = {
    numbers: /class="t">\s*\d+\s*·/.test(list),
    nav: nav,
    divRows: list.indexOf('<div class="visit') >= 0 && !/<a class="visit[ "]/.test(list),
    nestedLinks: nested(list),
    approxMark: /<a class="nav a_confirmar"[^>]*>.*?class="approx"/.test(list),
    disabledNoLink: list.indexOf('<span class="nav sin_ubicacion"') >= 0 && list.indexOf('<a class="nav sin_ubicacion"') < 0,
    legend: list.indexOf("nav-legend") >= 0 && list.indexOf("Dudosa o sin ubicación") >= 0,
    header: list.indexOf("0 de 4 hechas") >= 0,
    navHref: href ? href[1].replace(/&amp;/g, "&") : null,
  };

  // ---- inside the stop
  const v1 = screen(T, "#visita/801"), v2 = screen(T, "#visita/802"), v3 = screen(T, "#visita/803");
  const v4 = screen(T, "#visita/804");
  out.stop = {
    confirmed: [v1.indexOf('class="locband ok"') >= 0 && v1.indexOf("Ubicación confirmada") >= 0,
                v1.indexOf('class="btn nav-btn ok" href="' + NAV(-38.9516, -68.0591).replace(/&/g, "&amp;")) >= 0,
                v1.indexOf("Marcá «Llegué»") >= 0],
    approx: [v2.indexOf('class="locband approx a_confirmar"') >= 0 && v2.indexOf("Ubicación aproximada") >= 0,
             v2.indexOf("Marcá «Llegué» en la puerta y cerrá la visita al irte") >= 0,
             v3.indexOf("Ubicación dudosa") >= 0],
    none: v4.indexOf("Sin ubicación guardada") >= 0 && v4.indexOf("Buscar la dirección en Maps") >= 0 &&
      v4.indexOf("nav-btn ok") < 0,
    far: /lejos/i.test(v2),
  };

  // ---- tapping «Cómo llegar» does nothing else
  const before = ctx.__store.outbox.size;
  fire("click", el({ class: "nav a_confirmar", href: NAV(-38.9526, -68.0601) }));
  await flush();
  out.tapNav = ctx.__store.outbox.size - before + server.calls.filter((c) => c.url.indexOf("/sync") >= 0).length;

  // ---- the visit being typed survives the app being killed (Google Maps on
  // top, Android frees the memory): cash 300 typed, the phone goes to the
  // background, the app starts again from nothing and the stop is opened
  screen(T, "#visita/802");
  tap5("pay", "cash");
  type("cash", "300");
  const uuid1 = T.draft().visit_uuid;
  fire("visibilitychange");
  await flush();
  out.draft = { kept: !!(T.S.local.drafts && T.S.local.drafts[802]) };
  const kv = Object.fromEntries(ctx.__store.kv);
  T = freshApp({ app5: true, kv: kv });
  T.boot(); await flush();
  screen(T, "#visita/802");
  const d = T.draft() || {};
  out.draft.restored = { cash: d.cash, pay: d.pay, visit_uuid: d.visit_uuid === uuid1 };
  tap5("save");
  if (T.confirm()) tap3("confirm-yes");
  await flush();
  out.draft.afterSave = !!(T.S.local.drafts && T.S.local.drafts[802]);
  const sent = server.calls.filter((c) => c.url.indexOf("/sync") >= 0)
    .map((c) => c.body.events).reduce((a, b) => a.concat(b), [])
    .filter((e) => e.type === "visit" && e.payload.stop_id === 802);
  out.draft.oneVisit = sent.length;

  // ---- opened again from the icon (start_url /reparto, no hash): the last
  // screen comes back
  screen(T, "#visita/802");
  fire("visibilitychange");
  T = freshApp({ app5: true, kv: Object.fromEntries(ctx.__store.kv) });
  T.boot(); await flush();
  out.resume = ctx.location.hash;
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
