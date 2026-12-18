// 19.0.1.129.124: the pure helper of static/src/armado/armado.js for lines
// sold as packs of closed boxes. Prints the checks as JSON. Used by
// tests/test_v129_124_bultos_por_unidad.py.
//   node armado_v129_124.js <module root>
// - enPacks(bultos, factor, pedida): the boxes counted -> packs to store, or
//   null when they are not whole packs (the whole line is always accepted).
"use strict";
const fs = require("fs");
const path = require("path");

const root = process.argv[2];
const window = {};
const document = { body: { getAttribute: () => "" }, addEventListener() {} };
new Function("window", "document", fs.readFileSync(path.join(root, "static/src/armado/armado.js"), "utf8"))(
  window, document);
const A = window.DNArmado;
const out = {
  cero: A.enPacks(0, 10, 2),
  diez: A.enPacks(10, 10, 2),
  veinte: A.enPacks(20, 10, 2),
  quince: A.enPacks(15, 10, 2),
  uno: A.enPacks(1, 10, 2),
  mitadTodos: A.enPacks(15, 10, 1.5),
  nan: A.enPacks(NaN, 10, 2),
  palet: A.enPacks(150, 75, 2),
};
process.stdout.write(JSON.stringify(out));
