/* Delivery driver app, 19.0.1.129.28: «Reparto v2» (models/reparto_v2.py),
 * the owner-approved «cobro del repartidor» proposal, stages 1 and 2.
 *
 * Loaded after app3.js and app4.js, which work alone as before (a cached
 * older page never loads this file). Everything here runs only when the
 * downloaded route says `reparto_v2` (the server flag distri_pedido.reparto_v2)
 * or /reparto/api/home answers v2: with the flag off every hook returns
 * nothing and app3.js draws the screens of before.
 *
 * - The new visit (#visita/<id>): one screen with what is due already
 *   computed («Le toca pagar $ X»), «¿Devolvió algo?» «No / Sí» (26/11/2026,
 *   owner: «No» comes preselected) and «No se entregó» apart, the receipt
 *   code optional (never blocks: without it the visit goes «sin código»),
 *   «¿Cómo pagó?» (Efectivo, Transferencia, Mixto, Parcial, Ya estaba
 *   pagado, No pagó) and, with a transfer, «Sacar foto» or
 *   «Lo manda después · queda a mi cargo». It fills app3.js's draft and saves
 *   with app3.js's storeVisit: the same payload and the same outbox.
 * - «Mis comprobantes a reclamar» (#reclamar; 19.0.1.129.48: a block that
 *   opened the home screens; 19.0.1.129.82 (owner, 30/11): no block in Mi
 *   reparto any more, Inicio is where drivers see them and links here):
 *   the driver's own pending receipts, unpaid orders and charges, from
 *   /reparto/api/home (kept on the phone for no signal), with «Sacar foto»
 *   (a «receipt» event of that route, in the same outbox) and «Pedir por
 *   WhatsApp». They close by themselves on the server when the money
 *   arrives.
 * - The reminder of a route of an earlier day still open: a gentle notice,
 *   «Ahora no» hides it for the day. Never a block.
 * - #4 the driver's own order, kept on the phone (local.order) and sent to
 *   /reparto/api/order when there is signal. 19.0.1.129.48 (owner): no more
 *   «Cambiar el orden» screen with arrows; on the visits list a long press
 *   (LIFT_MS) lifts a pending visit, the finger drags it and releasing drops
 *   it. The visits already acted on go below the pending ones, muted, and
 *   are not dragged.
 *
 * 19.0.1.129.33 («Etapa 3b»), still only with the flag on:
 * - A tap the visit screen cannot take (the screen on display is older than
 *   the route's state: the route was closed on this phone, the order was
 *   held after a download, «Llegué» comes first...) says why in a toast and
 *   redraws the screen, instead of doing nothing. A closed route then shows
 *   «Ruta cerrada» with app3.js's «Reabrir la ruta» (129.25) when it applies.
 * - The customer's WhatsApp on «Ubicación y horarios» (#cliente/<id>, hook
 *   "customerHtml"): Confirmar / Corregir / Cargar, saved with app3.js's
 *   saveWhatsapp, the same «whatsapp» sync event and server validation as
 *   the old visit (models/reparto_sync.py _apply_whatsapp).
 */
(function () {
  "use strict";

  var APP = window.RepartoApp;
  if (!APP) return;

  var API_HOME = "/reparto/api/home";
  var API_ORDER = "/reparto/api/order";
  var HOME_EVERY_MS = 120000;
  var RECEIPT_INPUT_ACCEPT = "image/*,application/pdf,.pdf";
  var PAY_LABELS = { cash: "Efectivo", transfer: "Transferencia", mixed: "Mixto", partial: "Parcial",
                     already: "Ya estaba pagado", none: "No pagó" };

  var home = null;        // the last /reparto/api/home answer with v2
  var homeLoadedFor = null;
  var lastHome = 0, fetchingHome = false;
  var remindOff = "";     // the day «Ahora no» hid the reminder
  var sentPhotos = {};    // stop id -> a receipt photo queued from #reclamar
  // 19.0.1.129.119 (owner, 14/12/2026): stop id -> the amount the driver
  // typed for the photo of #reclamar. Never the whole debt: a customer may
  // pay it in two transfers; empty, the server reads it from the photo
  var claimAmounts = {};
  var orderTimer = null;
  var waEdit = null;      // 19.0.1.129.33: {stop_id, number} while the customer's WhatsApp is typed

  function h(v) { return APP.h(v); }
  function money(n) { return APP.money(n); }
  function round2(n) { return APP.round2(n); }
  function route() { return APP.route(); }
  function local() { return APP.local(); }
  function on() { var r = route(); return !!(r && r.reparto_v2); }
  function homeOn() { return on() || !!(home && home.v2); }
  function today() {
    var d = new Date();
    return d.getFullYear() + "-" + (d.getMonth() + 1) + "-" + d.getDate();
  }

  // ------------------------------------------------------------ the visit

  function dueBase(stop) {
    if (typeof stop.v2_due === "number") return stop.v2_due;
    if (stop.payments_paid) return 0;
    if (typeof stop.payments_due === "number") return Math.min(stop.payments_due, stop.order_amount || 0);
    return stop.order_amount || 0;
  }
  // «Le toca pagar»: what the order still owes, minus what he returns now
  // and (19.0.1.129.79) the credit notes he gives, «a confirmar» included.
  // 19.0.1.129.103: for a visit already saved the server sends `v2_due` as it
  // was before the visit (models/reparto_v2.py _distri_v2_due_before_visit):
  // the residual of now already had this visit's returns and money off, and
  // taking the returns off here again left «Le toca pagar» too low.
  function dueOf(stop, d) {
    return Math.max(round2(dueBase(stop) - APP.returnsAmount(stop, d ? d.returns : []) - creditsAmount(d)), 0);
  }

  // ------------------------------- 19.0.1.129.79: «Nota de crédito»

  // Owner (30/11/2026): ONE block, the familiar «¿Devolvió algo?». On «Sí»
  // the reason first: «Devolución» of a product of THIS order is the visit's
  // return as always (d.returns: distri.route.return, the depot's DEV, the
  // settlement); everything else is a credit note (d.credits): «Rotura» (no
  // stock), «Devolución» of an earlier sale (DEV when confirmed), «Error de
  // precio» / «Otro» (amount and a note).
  var NC_KINDS = [["devolucion", "Devolución"], ["rotura", "Rotura"], ["precio", "Error de precio"], ["otro", "Otro"]];
  function ncLabel(kind) {
    var k = NC_KINDS.filter(function (x) { return x[0] === kind; })[0];
    return k ? k[1] : "";
  }
  function ncWithProduct(kind) { return kind === "rotura" || kind === "devolucion"; }
  function creditsAmount(d) {
    return round2(((d && d.credits) || []).reduce(function (sum, c) {
      return sum + (c.state === "rejected" ? 0 : Number(c.amount) || 0);
    }, 0));
  }
  function ncDecided(c) { return c.state === "confirmed" || c.state === "rejected"; }
  // anything loaded in the block (returns or credit notes)
  function blockItems(d) { return (d.returns || []).length + ((d.credits || []).length); }
  function blockAnswered(d) {
    return d.returns_answer === "none" || (d.returns_answer === "yes" && blockItems(d) > 0);
  }
  // the visit's order lines, then the customer's earlier sales
  function ncLines(stop) {
    return (stop.lines || []).map(function (l) { return { id: l.id, product: l.product, qty: l.qty, unit_price: l.unit_price, order: "" }; })
      .concat((stop.credit_lines || []).map(function (l) {
        return { id: l.id, product: l.product, qty: l.qty, unit_price: l.unit_price, order: l.order };
      }));
  }
  function ncLine(stop, id) { return ncLines(stop).filter(function (l) { return l.id === id; })[0] || null; }
  function ncTop(stop, nc) {
    var line = ncLine(stop, nc.line_id);
    return line ? round2((Number(nc.qty) || 0) * (Number(line.unit_price) || 0)) : 0;
  }
  function ncFresh(kind) {
    return { kind: kind || "", line_id: null, qty: "", amount: 0, note: "", amountTyped: false, other: false };
  }

  function devolvioHtml(stop, d) {
    var out = "";
    d.returns.forEach(function (r, i) {
      var line = ncLine(stop, r.line_id) || {};
      out += '<div class="ret"><div class="split"><span><b>Devolución</b> · ' + APP.qty(r.qty) + " " + h(line.product) +
        "</span><b>− " + money((line.unit_price || 0) * r.qty) + '</b></div><div class="split small muted"><span>Motivo: ' +
        h(r.reason) + '</span><button class="link red" data-a5="ret-del" data-v="' + i + '">Quitar</button></div></div>';
    });
    d.credits.forEach(function (c, i) {
      var line = ncLine(stop, c.line_id);
      var sub = [c.note, line && line.order ? "Venta " + line.order : ""].filter(Boolean).join(" · ");
      out += '<div class="ret"><div class="split"><span><b>' + h(ncLabel(c.kind)) + "</b>" +
        (line ? " · " + APP.qty(c.qty) + " " + h(line.product) : "") + "</span><b>− " + money(c.amount) + "</b></div>" +
        '<div class="split small muted"><span>' + h(sub) + "</span>" +
        (c.state === "confirmed" ? '<span class="pill paid">Confirmada</span>' :
          c.state === "rejected" ? '<span class="pill not_paid">Rechazada</span>' :
          '<button class="link red" data-a5="nc-del" data-v="' + i + '">Quitar</button>') + "</div></div>";
    });
    var nc = d.nc;
    if (!nc) {
      out += '<button type="button" class="link" data-a5="nc-open">+ Otra devolución o descuento</button>';
    } else {
      out += '<div class="ret v2nc"><div class="small muted">¿Qué pasó?</div><div class="grid2">' +
        NC_KINDS.map(function (k) { return btn("nc-kind", k[0], k[1], nc.kind === k[0]); }).join("") + "</div>";
      if (ncWithProduct(nc.kind)) {
        var old = stop.credit_lines || [];
        // owner: only this order's products; «Es de otra compra» opens the earlier ones
        var list = nc.other ? old : (stop.lines || []);
        out += '<select class="inp" data-f5="nc-line"><option value="">Elegí el producto</option>' +
          list.map(function (l) {
            return '<option value="' + l.id + '"' + (nc.line_id === l.id ? " selected" : "") + ">" + h(l.product) +
              (nc.other ? " · " + h(l.order) : " (" + APP.qty(l.qty) + ")") + "</option>";
          }).join("") + "</select>" +
          (old.length ? '<button type="button" class="link small" data-a5="nc-other">' +
            (nc.other ? "‹ Volver a los productos de este pedido" : "Es de otra compra") + "</button>" : "") +
          '<div class="grid2"><input class="inp" data-f5="nc-qty" inputmode="decimal" placeholder="Cantidad" value="' +
          h(nc.qty || "") + '">' + (nc.kind === "rotura" ? ncAmountInput(nc) :
            '<div class="small muted v2ncamt">− ' + money(ncTop(stop, nc)) + "</div>") + "</div>";
      } else if (nc.kind) {
        out += ncAmountInput(nc);
      }
      if (nc.kind) {
        var ph = nc.kind === "rotura" ? "Nota (opcional)" : nc.kind === "devolucion" ? "Motivo (ej.: Vencido)" :
          "Qué pasó (obligatorio)";
        out += '<input class="inp" data-f5="nc-note" maxlength="200" placeholder="' + ph + '" value="' + h(nc.note || "") +
          '"' + (nc.kind === "devolucion" ? ' list="motivos5"' : "") + ">" +
          (nc.kind === "devolucion" ? '<datalist id="motivos5">' +
            APP.reasons.map(function (r) { return '<option value="' + h(r) + '">'; }).join("") + "</datalist>" : "");
      }
      out += '<div class="grid2"><button type="button" class="opt primary" data-a5="nc-add">Agregar</button>' +
        '<button type="button" class="opt second" data-a5="nc-cancel">Cancelar</button></div></div>';
    }
    return out + (d.credits.length || (nc && nc.kind && !(nc.kind === "devolucion" && !nc.other)) ?
      '<div class="small muted">Rotura, error de precio, otro y lo de otra compra quedan a confirmar en la rendición. ' +
      "Ya se descuentan de lo que le toca pagar.</div>" : "");
  }
  function ncAmountInput(nc) {
    return '<input class="inp money" data-f5="nc-amount" inputmode="decimal" placeholder="$ 0" value="' +
      (nc.amount ? h(money(nc.amount)) : "") + '">';
  }

  // the amount follows the quantity until the driver types his own
  function ncRefill(stop, nc) {
    if (ncWithProduct(nc.kind) && !nc.amountTyped) nc.amount = ncTop(stop, nc);
  }

  // what is already given back of a line of this order (returns and roturas)
  function lineUsed(d, lineId) {
    return d.returns.filter(function (r) { return r.line_id === lineId; })
      .concat(d.credits.filter(function (c) { return c.line_id === lineId && c.state !== "rejected"; }))
      .reduce(function (s, x) { return s + (Number(x.qty) || 0); }, 0);
  }

  // "" when the item can be added, else why not
  function ncAdd(stop, d) {
    var nc = d.nc || {};
    if (!nc.kind) return "Elegí el motivo.";
    var note = String(nc.note || "").trim();
    var item = { uuid: APP.uuid(), kind: nc.kind, line_id: null, qty: 0, amount: Number(nc.amount) || 0,
                 note: note, state: "draft" };
    if (ncWithProduct(nc.kind)) {
      var pool = nc.other ? (stop.credit_lines || []) : (stop.lines || []);
      var line = pool.filter(function (l) { return l.id === nc.line_id; })[0], q = (APP.parseLoose || APP.parseMoney)(nc.qty);
      if (!line) return "Elegí el producto.";
      if (!(q > 0)) return "Poné la cantidad.";
      if (q + (nc.other ? 0 : lineUsed(d, line.id)) > (Number(line.qty) || 0) + 1e-6) {
        return "Se vendieron " + APP.qty(line.qty) + ".";
      }
      var top = round2(q * (Number(line.unit_price) || 0));
      if (nc.kind === "devolucion") {
        if (!note) return "Poné el motivo de la devolución.";
        if (!nc.other) {
          // this order: the visit's return, the way it always was
          d.returns.push({ uuid: item.uuid, line_id: line.id, qty: q, reason: note });
          d.nc = null;
          d.auto = autoOn(stop, d);
          return "";
        }
        item.amount = top;
      } else if (!nc.amountTyped) item.amount = top;
      item.line_id = line.id; item.qty = q;
      if (item.amount > top + 0.01) return "No puede ser más que " + APP.qty(q) + " × " + money(line.unit_price) + ".";
    } else if (!note) return "Poné qué pasó (nota).";
    if (!(item.amount > 0)) return "Poné el importe.";
    d.credits.push(item);
    d.nc = null;
    d.auto = autoOn(stop, d);
    return "";
  }
  function shortOf(stop, d) {
    var paid = (d.cash || 0) + (d.transfer === "yes" ? d.transfer_amount || 0 : 0);
    return round2(dueOf(stop, d) - paid);
  }

  function usable(stop) {
    var l = local();
    return on() && !!stop && !stop.parcel && !stop.retained && !APP.redOf(stop) && !!l && !l.closed &&
      !APP.needsArrival(stop);
  }

  // 19.0.1.129.33: why a tap on the visit screen cannot be taken, "" when it
  // can. The screen on display may be older than the route's state.
  function closedText(what) {
    return APP.canReopen && APP.canReopen() ? "La ruta está cerrada: reabrila para corregir " + what + "." :
      // 25/11/2026: drivers no longer reopen; administración or caja does
      "La ruta está cerrada. Para corregir " + what + ", pedile a administración o caja que la reabra.";
  }
  function blockedReason(stop) {
    var l = local();
    if (!stop) return "Esta visita ya no está en la ruta.";
    if (!l || l.closed) return closedText("esta visita");
    if (!on()) return "La visita cambió de pantalla: revisala de nuevo.";
    if (stop.retained) return "Este pedido quedó retenido: no se entrega. Volvelo al depósito.";
    if (stop.parcel) return "Es una encomienda: se carga en su propia pantalla.";
    if (APP.redOf(stop)) return "Cliente en rojo: seguí los pasos de la pantalla.";
    if (APP.needsArrival(stop)) return "Primero tocá «Llegué».";
    return "";
  }

  // 19.0.1.129.103: the visit already saved carries money of its own (cash
  // or a transfer). The order then reads «paid» because of this very visit:
  // the screen keeps saying what it had to collect, not «Ya está pagado».
  function ownMoney(stop) {
    var v = APP.visitOf(stop);
    return !!v && v.outcome === "delivered" && ((v.cash || 0) > 0 || v.transfer === "yes");
  }
  // After the block «¿Devolvió algo?» changes, the amounts follow what is due
  // by themselves only on a visit never saved with money. On one already
  // saved (19.0.1.129.103) the cash and the transfer stay as the driver left
  // them until he changes them himself: a transfer with its receipt already
  // at the company is not rewritten because a return was added or removed.
  function autoOn(stop, d) {
    return !ownMoney(stop) && (d.pay === "cash" || d.pay === "transfer" || d.pay === "mixed");
  }
  // the transfer of the visit already saved that this edit takes out, or null
  function droppedTransfer(stop, d) {
    var v = APP.visitOf(stop);
    if (!v || v.outcome !== "delivered" || v.transfer !== "yes" || !(v.transfer_amount > 0)) return null;
    if (d.outcome === "delivered" && d.transfer === "yes" && d.transfer_amount > 0) return null;
    return { amount: v.transfer_amount, receipt: !!(v.receipt_photo || v.thumb) };
  }

  function modeOf(stop, v) {
    if (!v || v.outcome !== "delivered") return null;
    if (v.already_paid) return "already";
    if (v.no_payment) return "none";
    var transfer = v.transfer === "yes" ? v.transfer_amount || 0 : 0;
    if ((v.cash || 0) + transfer + 1 < dueOf(stop, v)) return "partial";
    if (v.cash > 0 && transfer > 0) return "mixed";
    if (transfer > 0) return "transfer";
    if (v.cash > 0) return "cash";
    return null;
  }

  function draftFor(stop) {
    var d = APP.getDraft();
    if (d && d.stop_id === stop.id && d.v2) return d;
    d = APP.newDraft(stop);
    // 19.0.1.129.105: a draft kept on the phone (Google Maps, the app
    // killed) comes back as it was left
    if (d.restored) {
      delete d.restored;
      d.v2 = true;
      APP.setDraft(d);
      return d;
    }
    var v = APP.visitOf(stop);
    d.v2 = true;
    d.pay = v ? modeOf(stop, v) : null;
    d.auto = false;
    d.credits = d.credits || [];
    d.nc = null;
    // a visit saved with credit notes only went as «none» on the wire
    if (d.credits.length && d.returns_answer === "none") d.returns_answer = "yes";
    if (!v && stop.payments_paid) { d.pay = "already"; d.already_paid = true; }
    APP.setDraft(d);
    return d;
  }

  // the amounts the chosen way of paying fills in (editable)
  function refill(stop, d) {
    var due = dueOf(stop, d);
    if (!d.auto) return;
    if (d.pay === "cash") d.cash = due;
    else if (d.pay === "transfer") d.transfer_amount = due;
    else if (d.pay === "mixed") d.transfer_amount = Math.max(round2(due - (d.cash || 0)), 0);
  }

  function setPay(stop, d, mode) {
    var due = dueOf(stop, d);
    d.pay = mode;
    d.already_paid = false; d.to_confirm = false; d.no_payment = false;
    d.auto = mode === "cash" || mode === "transfer" || mode === "mixed";
    if (mode === "cash") {
      d.transfer = "no"; d.transfer_amount = 0; d.receipt_answer = null; d.cash = due;
    } else if (mode === "transfer") {
      d.cash = 0; d.transfer = "yes"; d.transfer_amount = due;
    } else if (mode === "mixed") {
      if (!(d.cash > 0 && d.cash < due)) d.cash = 0;
      d.transfer = "yes"; d.transfer_amount = Math.max(round2(due - d.cash), 0);
    } else if (mode === "partial") {
      d.cash = 0; d.transfer = "no"; d.transfer_amount = 0; d.receipt_answer = null;
    } else {
      d.cash = 0; d.transfer = "no"; d.transfer_amount = 0; d.receipt_answer = null;
      if (mode === "already") {
        d.already_paid = true;
        d.to_confirm = !stop.payments_paid && !!stop.payments_to_confirm;
      } else if (mode === "none") d.no_payment = true;
    }
  }

  function shortHtml(stop, d) {
    if (!d.pay || d.pay === "already" || d.pay === "none") return "";
    var short = shortOf(stop, d);
    // 19.0.1.129.103: an edited visit keeps its amounts; say when they are over
    if (short < -1 && ownMoney(stop)) {
      return '<div class="small red-text v2short">Son ' + money(-short) + " más de lo que le toca pagar: " +
        "revisá el efectivo y la transferencia.</div>";
    }
    if (short <= 1) return "";
    return '<div class="small red-text v2short">Faltan ' + money(short) + ": " +
      (stop.v2_exempt ? "quedan a cuenta del cliente (tiene cuenta corriente). Se avisa al vendedor."
        : "quedan a tu cargo y se avisa al vendedor.") + "</div>";
  }

  function btn(action, value, label, onState, extra) {
    return '<button type="button" class="opt' + (extra ? " " + extra : "") + (onState ? " on" : "") +
      '" data-a5="' + action + '" data-v="' + value + '">' + label + "</button>";
  }

  function receiptHtml(stop, d) {
    var ra = d.receipt_answer, hasPhoto = !!(d.thumb || d.receipt_photo);
    var input = '<input type="file" accept="' + RECEIPT_INPUT_ACCEPT + '" data-f="rphoto" hidden>';
    var out = '<div class="label">Comprobante</div><div class="grid2">' +
      (hasPhoto ? '<button class="opt teal photo-btn' + (ra === "photo" ? " on" : "") + '" data-a="rcpt" data-v="photo">' +
        APP.icons.camera + "Foto lista</button>"
        : '<label class="opt teal photo-btn' + (ra === "photo" ? " on" : "") + '">' + APP.icons.camera +
        "Sacar foto" + input + "</label>") +
      '<button class="opt' + (ra === "not_yet" ? " on" : "") + '" data-a="rcpt" data-v="not_yet">Lo manda después · ' +
      "queda a mi cargo</button></div>";
    if (ra === "photo" && d.thumb) {
      out += '<div class="photo"><img src="' + d.thumb + '" alt="Foto del comprobante">' +
        '<label class="opt second">Cambiar foto' + input + "</label></div>";
    } else if (ra === "not_yet") {
      out += '<div class="small muted">Va a «Mis comprobantes a reclamar» y se cierra solo cuando llega a la empresa. ' +
        "Reclamarlo es tu responsabilidad.</div>";
    } else if (ra === "customer_wa" || ra === "forwarded") {
      out += '<div class="small muted">Respuesta anterior: el cliente lo manda. Queda pendiente a tu nombre.</div>';
    }
    return out;
  }

  function amountField(field, label, value) {
    return '<label class="field">' + label + '<input class="inp money" data-f="' + field +
      '" inputmode="decimal" placeholder="$ 0" value="' + (value ? h(money(value)) : "") + '"></label>';
  }

  function paymentHtml(stop, d) {
    var p = d.pay, out = "";
    if (p === "cash") out += amountField("cash", "Efectivo", d.cash);
    else if (p === "transfer") out += amountField("tamount", "Transferencia", d.transfer_amount);
    else if (p === "mixed") {
      out += amountField("cash", "Efectivo", d.cash) + amountField("tamount", "Transferencia", d.transfer_amount) +
        '<div class="small muted">La transferencia completa el resto sola.</div>';
    } else if (p === "partial") {
      out += amountField("cash", "Efectivo", d.cash);
      if (d.transfer === "yes") out += amountField("tamount", "Transferencia", d.transfer_amount);
      out += '<button type="button" class="link" data-a5="ptr">' +
        (d.transfer === "yes" ? "Sin transferencia" : "+ Una parte por transferencia") + "</button>";
    } else if (p === "already") {
      if (stop.payments_paid) {
        out += '<div class="small pay-paid"><b>Ya está pagado</b>' +
          (stop.payments_paid_how ? " (" + h(stop.payments_paid_how) + ")" : "") + ". No cobres nada.</div>";
      } else if (stop.payments_to_confirm) {
        out += '<div class="small pay-confirm">El cliente cargó un comprobante de ' +
          money(stop.payments_to_confirm_amount || 0) + " que cubre lo que debe: queda «a confirmar».</div>";
      } else {
        out += '<div class="small pay-confirm">El sistema todavía ve ' + money(dueBase(stop)) + " sin pagar. " +
          "Se guarda igual y administración lo revisa. No queda a tu nombre.</div>";
      }
    } else if (p === "none") {
      out += '<div class="small pay-confirm">El pedido (' + money(dueOf(stop, d)) + ") queda pendiente a tu " +
        "nombre hasta que se cobre: va a «Mis comprobantes a reclamar».</div>";
    }
    out += '<div id="v2-short">' + shortHtml(stop, d) + "</div>";
    if (d.transfer === "yes" && p !== "already" && p !== "none") out += receiptHtml(stop, d);
    return out;
  }

  // 26/11/2026 (drivers): the order's products to check with the customer,
  // as the old visit screen had them; the first 4, the rest folded
  // 19.0.1.129.59.1 (#13): each line with its unit price and subtotal;
  // (#14) «Ver / imprimir remito» opens the order's remito as it is now
  function linesHtml(stop) {
    var lines = stop.lines || [];
    function row(l) {
      var unit = Number(l.unit_price) || 0;
      return "<div><b>" + APP.qty(l.qty) + "</b><span>" + h(l.product) +
        '<small class="lpu">' + money(unit) + " c/u</small></span>" +
        '<span class="lsub">' + money(unit * (Number(l.qty) || 0)) + "</span></div>";
    }
    var out = '<div class="card v2lines"><div class="split"><b>' + (stop.parcels || 0) +
      (stop.parcels === 1 ? " bulto" : " bultos") + '</b><span class="small muted">Controlá con el cliente</span></div>';
    if (lines.length) {
      out += '<div class="lines">' + lines.slice(0, 4).map(row).join("") + "</div>";
      if (lines.length > 4) {
        out += '<details class="v2more"><summary class="link">Ver los ' + lines.length + " productos</summary>" +
          '<div class="lines">' + lines.slice(4).map(row).join("") + "</div></details>";
      }
    }
    return out + APP.remitoLink(stop) + "</div>";
  }

  function visitHtml(stop) {
    var d = draftFor(stop);
    refill(stop, d);
    var due = dueOf(stop, d), paid = !!stop.payments_paid && !ownMoney(stop);
    var nd = d.outcome === "not_delivered";
    var ret = APP.returnsAmount(stop, d.returns), nc = creditsAmount(d);
    var out = '<div class="head"><a class="back" href="#visitas">‹ Visitas</a><h1>' + h(stop.name) + "</h1>" +
      '<div class="sub">' + h([stop.order, (stop.parcels || 0) + (stop.parcels === 1 ? " bulto" : " bultos"),
        stop.address].filter(Boolean).join(" · ")) + "</div></div>" +
      '<div id="status">' + APP.statusBanner() + "</div>" +
      // 19.0.1.129.105: «Ubicación confirmada / aproximada» and «Cómo llegar»
      (APP.locationBand ? APP.locationBand(stop) : "") + APP.packedHtml(stop) +
      '<a class="place" href="#cliente/' + stop.id + '">' + APP.icons.pin +
      '<span class="txt"><b>Ubicación y horarios</b><span>' +
      h(APP.daysHoursText(APP.customerOf(stop)) || "Ver o cargar") + '</span></span><span class="chev">›</span></a>' +
      APP.accountLink(stop) + APP.noticeHtml(stop, "place-notice") + '<div class="body">';

    out += '<div class="card v2due' + (paid ? " paid" : "") + '"><div class="small muted">' +
      (paid ? "Ya está pagado" : "Le toca pagar") + '</div><div class="v2amount">' + money(paid ? 0 : due) + "</div>" +
      '<div class="small muted">Pedido ' + money(dueBase(stop)) + (ret ? " · devolución − " + money(ret) : "") +
      (nc ? " · nota de crédito − " + money(nc) : "") + "</div></div>";

    // 26/11/2026 (owner): «¿Devolvió algo?» only «No» / «Sí», «No» preselected;
    // «No se entregó» stays as its own option below
    out += '<div class="label">Entrega</div>' + linesHtml(stop) +
      '<div class="label">¿Devolvió algo?</div><div class="grid2">' +
      btn("deliv", "all", "No", !nd && d.returns_answer === "none") +
      btn("deliv", "ret", "Sí", !nd && d.returns_answer === "yes") + "</div>" +
      btn("deliv", "nd", "No se entregó", nd, "amberopt");

    if (nd) {
      out += '<div class="card"><label class="stack">¿Por qué no se entregó? (obligatorio al cerrar la ruta)' +
        '<input class="inp" data-f="reason" value="' + h(d.reason) + '" placeholder="Ej.: estaba cerrado"></label>' +
        '<div class="small muted">Los ' + (stop.parcels || 0) + " bultos vuelven al depósito.</div></div></div>" +
        '<div class="foot"><button class="btn" data-a="save-nd">Guardar: no se entregó</button></div>';
      return out;
    }
    if (d.returns_answer === "yes") out += '<div class="card v2ncs">' + devolvioHtml(stop, d) + "</div>";

    if (stop.code_hash && !stop.code_locked) {
      out += '<label class="field small">Código de recibido (opcional)<input class="inp code" data-f="code" ' +
        'inputmode="numeric" maxlength="4" autocomplete="off" value="' + h(d.code) + '"></label>' +
        '<div id="code-status">' + (d.code ? APP.codeStatus(stop) : "") + "</div>";
    }

    out += '<div class="label">¿Cómo pagó?</div><div class="grid3">' +
      btn("pay", "cash", "Efectivo", d.pay === "cash") +
      btn("pay", "transfer", "Transferencia", d.pay === "transfer") +
      btn("pay", "mixed", "Mixto", d.pay === "mixed") +
      btn("pay", "partial", "Parcial", d.pay === "partial") +
      btn("pay", "already", "Ya estaba pagado", d.pay === "already", "teal") +
      btn("pay", "none", "No pagó", d.pay === "none") + "</div>" +
      '<div class="card v2pay">' + paymentHtml(stop, d) + "</div>";

    out += '<label class="stack">Comentario (opcional)<input class="inp" data-f="comment" value="' + h(d.comment) +
      '" placeholder="Ej.: transfirió desde la cuenta del hijo"></label></div>' +
      '<div class="foot"><button class="btn" data-a5="save">Guardar visita</button></div>';
    return out;
  }

  function payText(stop, d) {
    if (d.pay === "already") return d.to_confirm ? "ya estaba pagado, a confirmar" :
      (stop.payments_paid ? "ya estaba pagado" : "ya estaba pagado (administración lo revisa)");
    if (d.pay === "none") return "no pagó: " + money(dueOf(stop, d)) + " quedan pendientes a tu nombre";
    var bits = [];
    if (d.cash > 0) bits.push("efectivo " + money(d.cash));
    if (d.transfer === "yes") {
      bits.push("transferencia " + money(d.transfer_amount) + (d.receipt_answer === "photo" ? " con foto" :
        " · comprobante a reclamar"));
    }
    return bits.join(" + ");
  }

  function save(stop) {
    var d = draftFor(stop);
    if (d.outcome === "not_delivered") return APP.actions["save-nd"](null, stop);
    var err = "";
    if (!blockAnswered(d)) err = d.returns_answer === "yes" ? "Cargá lo que devolvió." : "Tocá «No» o «Sí» en ¿Devolvió algo?";
    else if (!d.pay) err = "Elegí cómo pagó.";
    if (!err && d.pay !== "already" && d.pay !== "none") {
      if (d.pay === "cash" || d.transfer !== "yes") { d.transfer = "no"; d.transfer_amount = 0; d.receipt_answer = null; }
      if (d.pay === "transfer") d.cash = 0;
      if (isNaN(d.cash) || isNaN(d.transfer_amount)) err = "El importe no es un número.";
      else if (!((d.cash || 0) + (d.transfer_amount || 0) > 0)) err = "Poné cuánto pagó.";
      else if (d.pay === "mixed" && !(d.cash > 0 && d.transfer_amount > 0)) err = "En «Mixto» van efectivo y transferencia.";
      else if (d.transfer === "yes" && !(d.transfer_amount > 0)) err = "Poné el importe transferido.";
      else if (d.transfer === "yes" && !d.receipt_answer) err = "Comprobante: sacá la foto o tocá «Lo manda después».";
      else if (d.transfer === "yes" && d.receipt_answer === "photo" && !d.photo && !d.thumb && !d.receipt_photo) {
        err = "Sacá la foto del comprobante.";
      }
    }
    if (err) return APP.toast(err, true);
    // the code is optional: without a right one the visit goes «sin código»
    if (!d.code_ok) { d.code = ""; d.without_code = true; } else d.without_code = false;
    if (d.pay === "already" || d.pay === "none") setPay(stop, d, d.pay);
    else { d.already_paid = false; d.to_confirm = false; d.no_payment = false; }
    var short = d.pay === "already" || d.pay === "none" ? 0 : shortOf(stop, d);
    if (d.nc) return APP.toast("Terminá lo que estás cargando: «Agregar» o «Cancelar».", true);
    var credited = creditsAmount(d), dropped = droppedTransfer(stop, d);
    var text = stop.name + ": " + (d.returns.length ? "devolvió " + money(APP.returnsAmount(stop, d.returns)) :
      "entregó todo") + (credited ? ", nota de crédito − " + money(credited) + " (a confirmar)" : "") + ", " +
      payText(stop, d) + "." +
      (short > 1 ? " Faltan " + money(short) + (stop.v2_exempt ? ": quedan a cuenta del cliente." : ": quedan a tu cargo.") : "") +
      // 19.0.1.129.103: never drop a transfer already saved without saying so
      (dropped ? " OJO: esta visita tenía una transferencia de " + money(dropped.amount) +
        (dropped.receipt ? " con comprobante" : "") + " y ahora queda SIN transferencia. Si el cliente transfirió, " +
        "tocá «Volver» y cargala de nuevo." : "");
    APP.askConfirm({
      title: "¿Guardar la visita?", ok: "Sí, guardar", text: text,
      onOk: function () {
        var cwa = APP.whatsappOf(stop);
        APP.withGps("close_visit", "guardar la visita", function (gps) {
          if (d.transfer === "yes" && d.receipt_answer === "not_yet" && cwa.number) {
            window.open(APP.waLink(APP.waDigits(cwa.number), APP.visitClaim(stop, d.transfer_amount)), "_blank", "noopener");
          }
          // «Sí» with credit notes only: no goods back, «none» on the wire
          var wire = d.returns.length || d.returns_answer !== "yes" ? d :
            Object.assign({}, d, { returns_answer: "none" });
          APP.storeVisit(stop, wire, gps).then(function () { APP.toast("Visita guardada en el celular."); });
          APP.go("#visitas");
        });
      },
    });
  }

  // ------------------------------- 19.0.1.129.33: the customer's WhatsApp

  // on «Ubicación y horarios» (app3.js viewCustomer, hook "customerHtml")
  function customerHtml(stop) {
    var l = local();
    if (!on() || !stop || !l || l.closed) return "";
    var wa = APP.whatsappOf(stop), editing = !!(waEdit && waEdit.stop_id === stop.id);
    var out = '<div class="label">WhatsApp del cliente</div><div class="card v2wa"><div class="stack">';
    if (editing) {
      out += '<input class="inp" data-f5="cwa" inputmode="tel" value="' + h(waEdit.number) +
        '" placeholder="Ej.: 299 000-0000"></div><div class="grid2"><button class="opt primary" data-a5="cwa-save">' +
        'Guardar número</button><button class="opt second" data-a5="cwa-cancel">Cancelar</button></div>';
    } else if (wa.number) {
      out += '<span class="phone">' + h(wa.number) + "</span>" +
        (wa.confirmed ? '<span class="okline">' + APP.icons.check + "Confirmado</span>" : "") + "</div>" +
        '<div class="grid2"><button class="opt primary" data-a5="cwa-ok">Confirmar</button>' +
        '<button class="opt second" data-a5="cwa-edit">Corregir</button></div>';
    } else {
      out += '<span class="muted">El contacto no tiene número.</span></div>' +
        '<button class="opt primary" data-a5="cwa-edit">Cargar</button>';
    }
    return out + '<div class="small muted">Se guarda en el celular y se envía al sincronizar.</div></div>';
  }

  function customerWa(a, stop) {
    var l = local();
    if (!stop || !on() || !l || l.closed) {
      APP.toast(!stop ? "Este cliente ya no está en la ruta." : closedText("los datos del cliente"), true);
      return APP.rerender();
    }
    if (a === "cwa-edit") waEdit = { stop_id: stop.id, number: APP.whatsappOf(stop).number || "" };
    else if (a === "cwa-cancel") waEdit = null;
    else if (a === "cwa-ok") return APP.saveWhatsapp(stop, APP.whatsappOf(stop).number, "confirm");
    else if (a === "cwa-save") {
      var number = String(waEdit && waEdit.stop_id === stop.id ? waEdit.number : "").trim();
      if (number.replace(/\D/g, "").length < 8) return APP.toast("El número es muy corto.", true);
      var had = APP.whatsappOf(stop).number;
      waEdit = null;
      return APP.saveWhatsapp(stop, number, had ? "correct" : "load");
    }
    APP.rerender();
  }

  // ------------------------------------------------- «Mis comprobantes»

  function daysAgo(value) {
    if (!value) return "";
    var t = Date.parse(String(value).replace(" ", "T") + (/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? "" : "Z"));
    if (isNaN(t)) return "";
    var days = Math.floor((Date.now() - t) / 86400000);
    return days <= 0 ? "hoy" : days === 1 ? "ayer" : "hace " + days + " días";
  }

  function owedItems() {
    return ((home && home.receipts) || []).filter(function (r) { return r.state === "open" || r.state === "overdue"; });
  }
  function charges() { return (home && home.charges) || []; }

  function reminderHtml() {
    var stale = (home && home.stale_routes) || [];
    if (!stale.length || remindOff === today()) return "";
    var open = APP.otherRoutes(), r = stale[0], cur = route();
    var canOpen = open.some(function (x) { return x.id === r.id; }) && !(cur && cur.id === r.id);
    return '<div class="banner warn v2remind"><span>Tenés la ruta del ' + h(r.date) + " sin cerrar" +
      (stale.length > 1 ? " (y " + (stale.length - 1) + " más)" : "") + ". Cerrala cuando puedas.</span>" +
      (canOpen ? ' <button class="link" data-a="open-route" data-id="' + r.id + '">Abrirla</button>' : "") +
      ' <button class="link" data-a5="remind-off">Ahora no</button></div>';
  }

  // 19.0.1.129.48 (owner) opened the home screens with a «Mis comprobantes a
  // reclamar» block; 19.0.1.129.82 (owner, 30/11): removed from Mi reparto,
  // Inicio shows them and opens #reclamar. The buttons of a #reclamar row:
  function photoButton(r) {
    if (!r.route_id) return "";
    return '<label class="opt teal photo-btn">' + APP.icons.camera + "Sacar foto" +
      '<input type="file" accept="' + RECEIPT_INPUT_ACCEPT + '" data-f5="photo" data-stop="' + r.stop_id +
      '" data-route="' + r.route_id + '" hidden></label>';
  }
  // 19.0.1.129.119: the amount of this photo, typed by the driver or left empty
  function claimAmountInput(r) {
    if (!r.route_id) return "";
    var typed = claimAmounts[r.stop_id];
    return '<input class="inp money" data-f5="claim-amt" data-stop="' + r.stop_id + '" inputmode="decimal" ' +
      'placeholder="Importe del comprobante (si no lo sabés, dejalo vacío)" value="' + (typed ? h(money(typed)) : "") + '">';
  }
  function waButton(r) {
    return r.whatsapp ? '<a class="opt second" target="_blank" rel="noopener" href="' +
      h(APP.waLink(r.whatsapp, r.claim || "")) + '">Pedir por WhatsApp</a>' : "";
  }

  // the reminder of an open route stays, the same on every home screen
  function homeHtml() {
    if (!homeOn() || !home) return "";
    return reminderHtml();
  }

  function claimRow(r) {
    var late = r.state === "overdue", done = r.state === "fulfilled";
    var queued = sentPhotos[r.stop_id];
    var pill = done ? '<span class="pill paid">Llegó</span>' :
      queued ? '<span class="pill pendpill">Foto guardada en el celular · se envía sola</span>' :
      late ? '<span class="pill not_paid">Vencida desde ' + h(r.overdue_since) + "</span>" :
      '<span class="pill pendpill">Pendiente</span>';
    var out = '<div class="card rcpt' + (late ? " late" : "") + (done ? " done" : "") + '" style="gap:6px">' +
      '<div class="split"><b>' + h(r.name) + '</b><b class="' + (done ? "strike" : "") + '">' + money(r.amount) + "</b></div>" +
      '<div class="small"><b>' + h(APP.kindLabel(r.kind) || "") + "</b> · " + h(r.document || r.order) + " · " +
      h(daysAgo(r.delivered_at)) + "</div>" + pill;
    // 19.0.1.129.119: what the driver typed is not what the photo says
    if (r.amount_note) out += '<div class="small" style="color:var(--amber-text)">' + h(r.amount_note) + "</div>";
    if (!done && !queued) out += claimAmountInput(r);
    if (!done) out += '<div class="grid2">' + photoButton(r) + waButton(r) + "</div>";
    return out + "</div>";
  }

  function claimsHtml() {
    var cur = route();
    var back = cur ? (local() && local().departed ? "#visitas" : "#") : "#";
    var out = '<div class="head"><a class="back" href="' + back + '">‹ Volver</a><h1>Mis comprobantes a reclamar</h1>' +
      '<div class="sub">' + h(APP.user()) + "</div></div>" +
      '<div id="status">' + APP.statusBanner() + "</div>" + reminderHtml() + '<div class="body">';
    if (!home) {
      return out + '<div class="card small muted">Todavía no se descargó la lista. Abrí la app con señal.</div></div>';
    }
    var owed = owedItems(), list = charges();
    var resolved = (home.receipts || []).filter(function (r) { return r.state === "fulfilled"; });
    if (!owed.length && !list.length) {
      out += '<div class="card"><b>Nada pendiente.</b><div class="small muted">No tenés comprobantes para reclamar.</div></div>';
    }
    owed.forEach(function (r) { out += claimRow(r); });
    if (list.length) {
      out += '<div class="label">Otros pendientes</div>';
      list.forEach(function (c) {
        out += '<div class="card rcpt late" style="gap:6px"><div class="split"><b>' + h(c.name || c.label) + "</b><b>" +
          money(c.amount) + '</b></div><div class="small"><b>' + h(c.label) + "</b>" +
          (c.order ? " · " + h(c.order) : "") + (c.date ? " · " + h(c.date) : "") + "</div>" +
          (c.text ? '<div class="small muted">' + h(c.text) + "</div>" : "") + "</div>";
      });
    }
    if (resolved.length) {
      out += '<div class="label">Resueltas hoy</div>';
      resolved.forEach(function (r) { out += claimRow(r); });
    }
    out += '<div class="note">Te pedimos que nos ayudes a reclamarle a cada cliente su comprobante. ' +
      "Cada uno se cierra solo cuando el comprobante o el pago llega a la empresa, aunque llegue tarde.</div></div>";
    return out;
  }

  function sendPhoto(input) {
    var file = input.files && input.files[0];
    if (!file) return;
    var stopId = +input.getAttribute("data-stop"), routeId = +input.getAttribute("data-route");
    var amount = claimAmounts[stopId] || 0;
    APP.toast("Preparando el comprobante…");
    APP.readReceipt(file).then(function (res) {
      var payload = { photo_uuid: APP.uuid(), stop_id: stopId, visit_uuid: "", transfer_amount: amount,
                      photo: res.photo };
      sentPhotos[stopId] = true;
      return APP.enqueueRoute(routeId, "receipt", payload, "receipt5:" + stopId);
    }).then(function () {
      APP.toast("Comprobante guardado en el celular: se envía solo.");
      APP.rerender();
    }).catch(function (e) { APP.toast((e && e.message) || "No se pudo leer la foto.", true); });
  }

  function loadCachedHome() {
    var uid = APP.uid();
    if (uid === null || uid === undefined || homeLoadedFor === uid) return Promise.resolve();
    homeLoadedFor = uid;
    return Promise.all([APP.kvGet(APP.userKey("home")), APP.kvGet(APP.userKey("remindOff"))]).then(function (res) {
      if (APP.uid() !== uid) return;
      if (!home && res[0] && res[0].v2) home = res[0];
      remindOff = res[1] || "";
    }).catch(function () {});
  }

  function onHomeScreen() {
    var part = location.hash.replace(/^#/, "").split("/")[0];
    return part === "" || part === "visitas" || part === "reclamar" || part === "carga";
  }
  function typing() {
    var el = document.activeElement;
    return !!el && /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName || "");
  }

  function fetchHome(force) {
    var now = Date.now();
    if (fetchingHome || (!force && now - lastHome < HOME_EVERY_MS - 500)) return Promise.resolve();
    if (APP.uid() === null || APP.uid() === undefined) return Promise.resolve();
    fetchingHome = true; lastHome = now;
    var uid = APP.uid();
    return APP.fetchWithTimeout(API_HOME, { credentials: "same-origin", cache: "no-store" }, 15000)
      .then(function (res) {
        if (APP.isLoginPage(res)) throw new Error("auth");
        return res.json();
      }).then(function (data) {
        if (!data || !data.ok || APP.uid() !== uid) return;
        if (data.user_id && data.user_id !== uid) return;
        var before = JSON.stringify(home);
        home = data.v2 ? data : null;
        if (data.v2) sentPhotos = {};
        APP.kvSet(APP.userKey("home"), home);
        if (JSON.stringify(home) !== before && onHomeScreen() && !typing()) APP.rerender();
      }).catch(function () {})
      .then(function () { fetchingHome = false; });
  }

  // ------------------------------------------------------- #4 the order

  function applyOrder(r, order) {
    if (!r || !order || !order.length) return;
    var pos = {};
    order.forEach(function (id, i) { pos[id] = i; });
    var rank = function (s) { return pos[s.id] === undefined ? 100000 + (r.stops.indexOf(s)) : pos[s.id]; };
    var ranked = r.stops.map(function (s) { return { s: s, k: rank(s) }; });
    ranked.sort(function (a, b) { return a.k - b.k; });
    r.stops = ranked.map(function (x) { return x.s; });
  }

  function postOrder() {
    var r = route(), l = local();
    if (!r || !l || !l.order || !l.orderPending || l.routeId !== r.id) return;
    var routeId = r.id;
    APP.fetchWithTimeout(API_ORDER, { method: "POST", credentials: "same-origin", cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ route_id: routeId, stop_ids: l.order, user_id: APP.uid() }) }, 15000)
      .then(function (res) {
        if (APP.isLoginPage(res)) throw new Error("auth");
        // 404: the flag went off on the server; the order stays on this phone
        if (res.ok || res.status === 404 || res.status === 409) {
          var cur = local();
          if (cur && cur.routeId === routeId) { cur.orderPending = false; APP.saveLocal(); }
        }
      }).catch(function () {});
  }

  // the pending visits in their new order fill the places pending visits
  // had in the route; the visits already acted on keep theirs
  function commitOrder(pendingIds) {
    var r = route(), l = local();
    if (!r || !l) return;
    var byId = {};
    r.stops.forEach(function (s) { byId[s.id] = s; });
    var queue = pendingIds.map(function (id) { return byId[id]; }).filter(Boolean);
    var before = r.stops.map(function (s) { return s.id; }).join(",");
    var taken = {};
    queue.forEach(function (s) { taken[s.id] = true; });
    r.stops = r.stops.map(function (s) { return taken[s.id] ? queue.shift() : s; });
    var ids = r.stops.map(function (s) { return s.id; });
    if (ids.join(",") !== before) {
      l.order = ids;
      l.orderPending = true;
      APP.saveRoute();
      APP.saveLocal();
      clearTimeout(orderTimer);
      orderTimer = setTimeout(postOrder, 1500);
    }
    APP.rerender();
  }

  // --- reorder by long press and drag (Pointer Events, touch and mouse).
  // A short tap is still a tap (it opens the visit) and a swipe still
  // scrolls the page: only a finger held still for LIFT_MS lifts the card.
  // From then on touchmove is cancelled so the page does not scroll, and
  // near the top or bottom edge the page scrolls by itself.
  var LIFT_MS = 350, SLOP = 10, EDGE = 72;
  var drag = null;          // {el, pointerId, x, y, lastY, grab, lifted}
  var swallowClick = false; // the click that may follow a drop

  function canDrag() { var l = local(); return on() && !!l && l.departed && !l.closed; }
  function visitAttrs(s, st) {
    return canDrag() && st === "pending" ? ' data-drag="' + s.id + '" draggable="false"' : "";
  }
  function cardOf(t) { return t && t.closest ? t.closest("[data-drag]") : null; }
  // the next / previous draggable card (the pending cards are contiguous)
  function sib(el, dir) {
    var n = el[dir];
    return n && n.getAttribute && n.getAttribute("data-drag") ? n : null;
  }
  function midOf(n) { var r = n.getBoundingClientRect(); return r.top + r.height / 2; }
  function bodyClass(add) {
    var b = document.body;
    if (b && b.classList) b.classList[add ? "add" : "remove"]("v2dragging");
  }

  function lift(d) {
    if (drag !== d || d.lifted) return;
    d.lifted = true;
    d.grab = d.y - d.el.getBoundingClientRect().top;
    d.el.classList.add("v2lift");
    bodyClass(true);
    if (typeof navigator.vibrate === "function") { try { navigator.vibrate(15); } catch (e) { /* no vibration */ } }
    follow();
    edgeLoop(d);
  }

  // the neighbours step around the lifted card; the card itself never
  // leaves the DOM, so its pointer stream goes on
  function follow() {
    var el = drag.el, n;
    el.style.transform = "";
    var r = el.getBoundingClientRect(), center = drag.lastY - drag.grab + r.height / 2;
    while ((n = sib(el, "nextElementSibling")) && center > midOf(n)) el.parentNode.insertBefore(n, el);
    while ((n = sib(el, "previousElementSibling")) && center < midOf(n)) el.parentNode.insertBefore(n, el.nextSibling);
    var top = el.getBoundingClientRect().top;
    el.style.transform = "translateY(" + Math.round(drag.lastY - drag.grab - top) + "px) scale(1.02)";
  }

  function edgeLoop(d) {
    if (drag !== d || !d.lifted) return;
    var hgt = window.innerHeight || 0, y = d.lastY, step = 0;
    if (y < EDGE) step = -Math.ceil((EDGE - y) / 6);
    else if (hgt && y > hgt - EDGE) step = Math.ceil((y - (hgt - EDGE)) / 6);
    if (step && window.scrollBy) { window.scrollBy(0, step); follow(); }
    var next = function () { edgeLoop(d); };
    if (window.requestAnimationFrame) window.requestAnimationFrame(next);
    else setTimeout(next, 16);
  }

  function endDrag(commit) {
    var d = drag;
    drag = null;
    if (!d) return;
    clearTimeout(d.timer);
    if (!d.lifted) return;
    swallowClick = true;
    setTimeout(function () { swallowClick = false; }, 400);
    d.el.classList.remove("v2lift");
    d.el.style.transform = "";
    bodyClass(false);
    if (!commit) return APP.rerender();
    var first = d.el, n, ids = [];
    while ((n = sib(first, "previousElementSibling"))) first = n;
    for (n = first; n; n = sib(n, "nextElementSibling")) ids.push(+n.getAttribute("data-drag"));
    commitOrder(ids);
  }

  document.addEventListener("pointerdown", function (ev) {
    if (drag) return endDrag(false); // a second finger: no drag
    if (ev.pointerType === "mouse" && ev.button !== 0) return;
    // 19.0.1.129.105: a long press on «Cómo llegar» is never a drag
    if (ev.target && ev.target.closest && ev.target.closest(".nav")) return;
    var el = cardOf(ev.target);
    if (!el || !canDrag()) return;
    var d = { el: el, pointerId: ev.pointerId, x: ev.clientX, y: ev.clientY, lastY: ev.clientY, lifted: false };
    drag = d;
    d.timer = setTimeout(function () { lift(d); }, LIFT_MS);
  });
  document.addEventListener("pointermove", function (ev) {
    if (!drag || ev.pointerId !== drag.pointerId) return;
    if (!drag.lifted) {
      // moved before the long press: a scroll or a swipe, not a drag
      if (Math.abs(ev.clientX - drag.x) > SLOP || Math.abs(ev.clientY - drag.y) > SLOP) endDrag(false);
      return;
    }
    if (ev.preventDefault) ev.preventDefault();
    drag.lastY = ev.clientY;
    follow();
  });
  document.addEventListener("pointerup", function (ev) {
    if (drag && ev.pointerId === drag.pointerId) endDrag(true);
  });
  document.addEventListener("pointercancel", function () { endDrag(false); });
  // touch-action is decided when the finger lands, so the page would scroll:
  // a cancelled touchmove keeps it still while a card is lifted
  document.addEventListener("touchmove", function (ev) {
    if (drag && drag.lifted && ev.cancelable) ev.preventDefault();
  }, { passive: false });
  // no link menu on the long press, no native link drag with the mouse
  document.addEventListener("contextmenu", function (ev) { if (drag) ev.preventDefault(); });
  document.addEventListener("dragstart", function (ev) { if (cardOf(ev.target)) ev.preventDefault(); });
  // the click a mouse release may fire after a drop does not open the visit
  document.addEventListener("click", function (ev) {
    if (!swallowClick) return;
    swallowClick = false;
    ev.preventDefault();
    if (ev.stopPropagation) ev.stopPropagation();
  }, true);
  window.addEventListener("scroll", function () { if (drag && !drag.lifted) endDrag(false); }, { passive: true });

  // ------------------------------------------------------------ hooks

  function view(part, id) {
    if (part === "reclamar" && homeOn()) return claimsHtml();
    var r = route(), l = local();
    if (!r || !l || l.closed) return null;
    if (part === "visita") {
      var stop = APP.stopById(id);
      if (usable(stop)) return visitHtml(stop);
    }
    return null;
  }

  function visitsTools() {
    var l = local();
    return on() && l && l.departed && !l.closed ?
      " Para cambiar el orden, mantené apretado un cliente y arrastralo." : "";
  }

  function routeApplied() {
    var r = route(), l = local();
    if (r && l && l.routeId === r.id && l.order) applyOrder(r, l.order);
    loadCachedHome().then(function () {
      fetchHome(false);
      if (l && l.orderPending) postOrder();
    });
  }

  // ------------------------------------------------------------ events

  document.addEventListener("click", function (ev) {
    var el = ev.target.closest && ev.target.closest("[data-a5]");
    if (!el || el.disabled) return;
    ev.preventDefault();
    var a = el.getAttribute("data-a5"), v = el.getAttribute("data-v");
    var stop = APP.stopById(location.hash.replace(/^#/, "").split("/")[1]);
    if (a === "remind-off") {
      remindOff = today();
      if (APP.uid() !== null) APP.kvSet(APP.userKey("remindOff"), remindOff);
      return APP.rerender();
    }
    if (a.indexOf("cwa-") === 0) return customerWa(a, stop);
    // 19.0.1.129.33: say why instead of doing nothing, and show the real state
    if (!stop || !usable(stop)) {
      APP.toast(blockedReason(stop) || "Esta visita no se puede cambiar ahora.", true);
      return APP.rerender();
    }
    var d = draftFor(stop);
    if (a === "deliv") {
      if (v === "nd") d.outcome = "not_delivered";
      else {
        d.outcome = "delivered";
        if (v === "all") {
          d.returns_answer = "none"; d.returns = []; d.nc = null;
          // the ones decided at the settlement stay (the server keeps them)
          d.credits = d.credits.filter(ncDecided);
          if (d.credits.length) d.returns_answer = "yes";
          d.auto = autoOn(stop, d);
          refill(stop, d);
        } else {
          d.returns_answer = "yes";
          if (!blockItems(d) && !d.nc) d.nc = ncFresh();
        }
      }
    } else if (a === "pay") setPay(stop, d, v);
    else if (a === "nc-open") d.nc = ncFresh();
    else if (a === "nc-other" && d.nc) { d.nc.other = !d.nc.other; d.nc.line_id = null; ncRefill(stop, d.nc); }
    else if (a === "nc-cancel") d.nc = null;
    else if (a === "nc-kind" && d.nc) {
      d.nc.kind = v;
      if (!ncWithProduct(v)) { d.nc.line_id = null; d.nc.qty = ""; if (!d.nc.amountTyped) d.nc.amount = 0; }
      ncRefill(stop, d.nc);
    } else if (a === "nc-del") {
      var gone = d.credits[+v];
      if (gone && !ncDecided(gone)) d.credits.splice(+v, 1);
      d.auto = autoOn(stop, d);
      refill(stop, d);
    } else if (a === "ret-del") {
      d.returns.splice(+v, 1);
      d.auto = autoOn(stop, d);
      refill(stop, d);
    } else if (a === "nc-add") {
      var why = ncAdd(stop, d);
      if (why) return APP.toast(why, true);
      refill(stop, d);
    }
    else if (a === "ptr") {
      if (d.transfer === "yes") { d.transfer = "no"; d.transfer_amount = 0; d.receipt_answer = null; }
      else { d.transfer = "yes"; d.transfer_amount = 0; }
    } else if (a === "save") return save(stop);
    APP.rerender();
  });

  document.addEventListener("input", function (ev) {
    var el = ev.target, f = el.getAttribute && el.getAttribute("data-f");
    // 19.0.1.129.33: the customer's WhatsApp being typed (data-f5: app3.js
    // reads data-f="wa" into the visit draft, which this screen does not have)
    if (el.getAttribute && el.getAttribute("data-f5") === "cwa") {
      if (waEdit) waEdit.number = el.value;
      return;
    }
    var f5 = el.getAttribute && el.getAttribute("data-f5");
    if (f5 && f5.indexOf("nc-") === 0) return ncInput(el, f5);
    if (f5 === "claim-amt") { claimAmounts[+el.getAttribute("data-stop")] = APP.parseMoney(el.value) || 0; return; }
    if (f !== "cash" && f !== "tamount") return;
    var stop = APP.stopById(location.hash.replace(/^#/, "").split("/")[1]);
    var d = APP.getDraft();
    if (!stop || !d || !d.v2 || d.stop_id !== stop.id) return;
    // app3.js already read the amount into the draft
    if (d.pay === "mixed" && f === "cash") {
      d.transfer_amount = Math.max(round2(dueOf(stop, d) - (d.cash || 0)), 0);
      var t = document.querySelector('[data-f="tamount"]');
      if (t) t.value = d.transfer_amount ? money(d.transfer_amount) : "";
    } else d.auto = false;
    var box = document.getElementById("v2-short");
    if (box) box.innerHTML = shortHtml(stop, d);
  });

  function ncInput(el, f5) {
    var stop = APP.stopById(location.hash.replace(/^#/, "").split("/")[1]);
    var d = APP.getDraft();
    if (!stop || !d || !d.v2 || d.stop_id !== stop.id || !d.nc) return;
    var nc = d.nc;
    if (f5 === "nc-line") nc.line_id = +el.value || null;
    else if (f5 === "nc-qty") nc.qty = el.value;
    else if (f5 === "nc-note") nc.note = el.value;
    else if (f5 === "nc-amount") { nc.amount = APP.parseMoney(el.value); nc.amountTyped = true; return; }
    if (f5 === "nc-line" || f5 === "nc-qty") {
      ncRefill(stop, nc);
      var a = document.querySelector('[data-f5="nc-amount"]');
      if (a && !nc.amountTyped) a.value = nc.amount ? money(nc.amount) : "";
      var shown = document.querySelector(".v2ncamt");
      if (shown) shown.textContent = "− " + money(ncTop(stop, nc));
    }
  }

  document.addEventListener("change", function (ev) {
    var el = ev.target;
    if (el && el.getAttribute && el.getAttribute("data-f5") === "nc-line") return ncInput(el, "nc-line");
    // 19.0.1.129.108 (H-19): «25,000» asks «¿Quisiste decir…?» (app3.js moneyCheck)
    if (el && el.getAttribute && el.getAttribute("data-f5") === "nc-amount" && APP.moneyCheck) {
      APP.moneyCheck(el);
      return;
    }
    if (el && el.getAttribute && el.getAttribute("data-f5") === "photo") sendPhoto(el);
  });

  setInterval(function () {
    loadCachedHome();
    if (document.visibilityState === "visible" && onHomeScreen()) fetchHome(false);
  }, 30000);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") fetchHome(false);
  });

  // 19.0.1.129.33: a WhatsApp half typed does not follow to another screen
  window.addEventListener("hashchange", function () { waEdit = null; });

  var ext = window.RepartoExt || {};
  ext.view = view;
  ext.customerHtml = customerHtml;
  ext.homeHtml = homeHtml;
  ext.visitsTools = visitsTools;
  ext.visitsGrouped = function () { return on(); };
  ext.visitAttrs = visitAttrs;
  ext.dragging = function () { return !!(drag && drag.lifted); };
  ext.routeApplied = routeApplied;
  window.RepartoExt = ext;
  // for tests (tests/data/reparto_v129_28.js)
  window.RepartoV2 = { dueOf: dueOf, shortOf: shortOf, home: function () { return home; },
                       creditsAmount: creditsAmount, ncAdd: ncAdd,
                       blockedReason: blockedReason, droppedTransfer: droppedTransfer,
                       fetchHome: fetchHome, postOrder: postOrder, save: save, setHome: function (x) { home = x; },
                       // 19.0.1.129.114: «Usar este orden» / «Deshacer» of app6.js
                       // («Ruta sugerida») go through the same reorder and sync
                       commitOrder: commitOrder, canDrag: canDrag };
  if (route()) { routeApplied(); APP.rerender(); }
})();
