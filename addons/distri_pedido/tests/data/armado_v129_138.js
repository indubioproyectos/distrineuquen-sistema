// 19.0.1.129.138: the «Orden del día» helpers of static/src/armado/armado.js.
// Prints the checks as JSON. Used by tests/test_v129_138_armado_zonas.py.
//   node armado_v129_138.js <module root>
// - moverZona: one place up / down, unchanged at the ends or for an unknown
//   key, never changing its input;
// - posicion: where a dragged tag goes among the other tags' centres.
"use strict";
const fs = require("fs");
const path = require("path");

const root = process.argv[2];
const window = {};
const document = { body: { getAttribute: () => "" }, addEventListener() {} };
new Function("window", "document", fs.readFileSync(path.join(root, "static/src/armado/armado.js"), "utf8"))(
  window, document);
const A = window.DNArmado;
const keys = ["centro", "oeste", "sin_ubicacion", "centenario", "plottier_senillosa"];
const original = keys.slice();
const out = {
  arriba: A.moverZona(keys, "oeste", -1),
  abajo: A.moverZona(keys, "centro", 1),
  primeroArriba: A.moverZona(keys, "centro", -1),
  ultimoAbajo: A.moverZona(keys, "plottier_senillosa", 1),
  desconocido: A.moverZona(keys, "zapala", 1),
  original: keys,
  posiciones: [A.posicion([100, 200, 300], 50), A.posicion([100, 200, 300], 150),
               A.posicion([100, 200, 300], 250), A.posicion([100, 200, 300], 999)],
};
if (JSON.stringify(original) !== JSON.stringify(keys)) { process.exit(2); }
process.stdout.write(JSON.stringify(out));
