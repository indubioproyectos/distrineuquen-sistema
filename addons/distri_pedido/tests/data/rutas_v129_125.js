// 19.0.1.129.125: the pure helpers of static/src/rutas/rutas.js (window.DNRutas).
// Prints the checks as JSON. Used by tests/test_v129_125_planificacion_carriles.py.
//   node rutas_v129_125.js <module root>
"use strict";
const fs = require("fs");
const path = require("path");

const root = process.argv[2];
const window = {};
const document = { getElementById: () => null, body: { getAttribute: () => "" }, addEventListener() {} };
new Function("window", "document", fs.readFileSync(path.join(root, "static/src/rutas/rutas.js"), "utf8"))(
  window, document);
const R = window.DNRutas;
const out = {
  fmt: [R.fmt(0), R.fmt(84), R.fmt(1234), R.fmt(1234567), R.fmt(-1500)],
  badgeRoute: R.dropBadge({ count: 3, parcels: 14 }, 23, 84, "route"),
  badgeFull: R.dropBadge({ count: 2, parcels: 30 }, 60, 84, "route"),
  badgeNoCap: R.dropBadge({ count: 1, parcels: 1 }, 0, 0, "route"),
  badgeRoad: R.dropBadge({ count: 1, parcels: 4 }, 40, 84, "road"),
  badgeDepot: R.dropBadge({ count: 2, parcels: 5 }, 0, 0, "depot"),
  range: R.rangeIds(["1", "2", "3", "4", "5"], "4", "2"),
  rangeNoAnchor: R.rangeIds(["1", "2", "3"], "9", "2"),
  rangeGone: R.rangeIds(["1", "2", "3"], "1", "9"),
  ghost1: R.ghostLines([{ client: "Kiosco Uno", parcels: 1 }]),
  ghost2: R.ghostLines([{ client: "A", parcels: 4 }, { client: "B", parcels: 6 }]),
  ghost3: R.ghostLines([{ client: "A", parcels: 4 }, { client: "B", parcels: 6 }, { client: "C", parcels: 4 }]),
  // the sticky block ends at 300, the window at 900, edges of 100 px, 30 max
  edge: [R.edgeSpeed(250, 300, 900, 100, 30), R.edgeSpeed(300, 300, 900, 100, 30),
         R.edgeSpeed(350, 300, 900, 100, 30), R.edgeSpeed(600, 300, 900, 100, 30),
         R.edgeSpeed(850, 300, 900, 100, 30), R.edgeSpeed(900, 300, 900, 100, 30)],
  wheel: [R.wheelPixels(100, 0, 900), R.wheelPixels(3, 1, 900), R.wheelPixels(1, 2, 900)],
  keys: [R.keyLane("2", [{ key: "1", id: "10" }, { key: "2", id: "11" }]),
         R.keyLane("7", [{ key: "1", id: "10" }]), R.keyLane("1", [{ key: "", id: "12" }])],
};
process.stdout.write(JSON.stringify(out));
