// 19.0.1.129.72: «Nueva venta» on the PC (static/src/nueva_venta/planilla.js)
// keeps the rows in entry order while the user types (129.71 regrouped them
// under per-list headings, moving the row being typed). Prints the checks as
// JSON; used by tests/test_listas_especial_tilde.py.
//   node planilla_v129_72.js <module root>
// - the per-origin groups are still computed (for the subtotals);
// - the rows are painted in entry order, never by group;
// - a small origin tag per row (only when the catalog carries `origen`,
//   which it does only for gerencia, administración and sistemas);
// - the per-origin subtotals go to the totals area, only when mixed.
"use strict";
const fs = require("fs");
const path = require("path");

const root = process.argv[2];
const read = (p) => fs.readFileSync(path.join(root, p), "utf8");
const out = {};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// 19.0.1.129.108: the kit's amount rule (dn_head loads it before planilla.js)
const DNMonto = require(path.join(root, "static/src/kit/montos.js"));
const window = { DNMonto };
const src = read("static/src/nueva_venta/planilla.js");
new Function("window", "document", src)(window, undefined);
const P = window.DNPlanilla;

const productos = [
  { id: 1, nombre: "A", unidad: "U", precio: 100, origen: "general" },
  { id: 2, nombre: "B", unidad: "U", precio: 50, origen: "distribuidora" },
  { id: 3, nombre: "C", unidad: "U", precio: 10, origen: "especial" },
];
const g = new P.Lineas(productos);
g.cargar([{ id: 1, cantidad: 2 }, { id: 2, cantidad: 3 }, { id: 3, cantidad: 1 }]);
out.groupsStillComputedForSubtotals = same(g.grupos().map((x) => [x.origen, x.filas, x.total]),
  [["distribuidora", [1], 150], ["especial", [2], 10], ["general", [0], 200]]);

// the row tag: short, per origin, nothing without one
out.originTag = P.etiquetaOrigen("distribuidora") === "Distribuidora" &&
  P.etiquetaOrigen("especial") === "Especial" && P.etiquetaOrigen("general") === "General" &&
  P.etiquetaOrigen(undefined) === "" && P.etiquetaOrigen("otra") === "";

// the totals area: one row per origin with its subtotal, only when mixed
const plata = (n) => "$ " + n;
const html = P.subtotalesOrigen(g.grupos(), plata);
out.subtotalsInTotalsArea = (html.match(/<tr class="pl-origen-sub"/g) || []).length === 3 &&
  html.indexOf("Lista distribuidora") < html.indexOf("Lista especial") &&
  html.indexOf("Lista especial") < html.indexOf("Lista general") && html.indexOf("$ 150") > 0;
out.noSubtotalsWhenOneList = P.subtotalesOrigen(null, plata) === "";

// the rows: entry order, no per-group headings inside the lines
const pintar = /function pintarFilas\(\) \{([\s\S]*?)\n {2}function pintarTotales/.exec(src);
const cuerpo = pintar ? pintar[1] : "";
out.rowsPaintedInEntryOrder = !!cuerpo && cuerpo.indexOf("grupos()") === -1 &&
  cuerpo.indexOf("pl-grupo") === -1 && /tbody\.innerHTML = lineas\.filas\.map\(filaHtml\)/.test(cuerpo);
out.rowCarriesTheTag = /etiquetaOrigen\(p\.origen\)/.test(cuerpo) && /pl-origen/.test(cuerpo);
const totales = /function pintarTotales\(\) \{([\s\S]*?)\n {2}function /.exec(src);
out.totalsPaintTheSubtotals = !!totales && /subtotalesOrigen\(lineas\.grupos\(\)/.test(totales[1]);
const xml = read("views/nueva_venta_planilla.xml");
// a tbody of their own right above the total (tfoot)
out.totalsAreaHasTheirPlace = /id="pl-filas"[\s\S]*<tbody id="pl-origenes"[\s\S]*<tfoot>[\s\S]*id="pl-total"/.test(xml);

process.stdout.write(JSON.stringify(out));
