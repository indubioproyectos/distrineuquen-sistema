/* node tests/js/test_montos.js — the same table as tests/test_v129_108_montos.py
 * for static/src/kit/montos.js (19.0.1.129.108). The project has no JS test
 * runner; this file is not loaded by Odoo. Exit code 1 on a failure. */
'use strict';
var M = require('../../static/src/kit/montos.js');
var ok = [
  ['25000', 25000], ['25.000', 25000], ['25.000,50', 25000.5], ['25000,5', 25000.5],
  ['$ 25.000', 25000], ['$25.000', 25000], ['1.234.567,89', 1234567.89], ['1,5', 1.5],
  ['25,00', 25], ['1500.5', 1500.5], ['-25.000', -25000], ['0', 0], ['1.500', 1500],
  ['  2.500,75 ', 2500.75], ['25 000', 25000]
];
var ambiguos = [['25,000', [25000, 25]], ['1,500', [1500, 1.5]], ['0,500', [500, 0.5]],
  ['-1,500', [-1500, -1.5]], ['$ 25,000', [25000, 25]]];
var invalidos = ['abc', '1.5', '12.50', '1.250,000', '1,500.50', '25,', ',5', '1,5,0', '1.50.0',
  '25.00.000', '-', '1e5', '0x10', '25,0000'];
var vacios = ['', '   ', '$', null, undefined];
var fallas = 0;
function check(cond, msg) { if (!cond) { fallas++; console.log('FAIL', msg); } }
ok.forEach(function (c) { var r = M.leer(c[0]); check(r.estado === 'ok' && r.valor === c[1], JSON.stringify(c) + ' -> ' + JSON.stringify(r)); });
ambiguos.forEach(function (c) {
  var r = M.leer(c[0]);
  check(r.estado === 'ambiguo' && r.opciones[0] === c[1][0] && r.opciones[1] === c[1][1], JSON.stringify(c) + ' -> ' + JSON.stringify(r));
});
invalidos.forEach(function (t) { check(M.leer(t).estado === 'invalido', t + ' -> ' + JSON.stringify(M.leer(t))); });
vacios.forEach(function (t) { check(M.leer(t).estado === 'vacio', String(t) + ' -> ' + JSON.stringify(M.leer(t))); });
check(M.formato(25000) === '$ 25.000', 'formato 25000 ' + M.formato(25000));
check(M.formato(25000.5) === '$ 25.000,50', 'formato 25000.5');
check(M.formato(1234567.89) === '$ 1.234.567,89', 'formato 1234567.89');
check(M.pregunta('25,000') === '¿Quisiste decir $ 25.000 o $ 25?', 'pregunta ' + M.pregunta('25,000'));
check(M.escrito(25000) === '25000' && M.escrito(1.5) === '1,50' && M.escrito(25) === '25', 'escrito');
// what is written back after the question is never ambiguous again
ambiguos.forEach(function (c) { c[1].forEach(function (v) { check(M.leer(M.escrito(v)).estado === 'ok' && M.valor(M.escrito(v)) === v, 'escrito ' + v); }); });
console.log(fallas ? fallas + ' failed' : 'all ' + (ok.length + ambiguos.length + invalidos.length + vacios.length) + ' cases OK');
process.exit(fallas ? 1 : 0);
