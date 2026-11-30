"""19.0.1.129.86 (owner, 30/11): «Editar venta» changes the customer of a
sale (writer key `cliente`, models/venta_flexible.py). A sale loaded on the
wrong customer is put right without voiding it and loading it again.

- Who: «Ventas: edición total», as every edit. Refused: a generic, archived
  or other company's customer; the same customer (that is `entrega`); a
  sale with a return or a credit note (as «Anular venta»); a voucher of a
  journal with fiscal documents; a change of `cobrado` in the same edit.
- The order: customer, invoicing address and delivery point (`entrega`, one
  of the new customer's addresses; by default its own delivery address).
  Seller, team, terms, fiscal position and parcel rule stay. The price list
  follows the new customer, written low level (core refuses it on a
  confirmed order): the prices of the sale stay, a product added later is
  priced by the new list. Order link and receipt code stay (owner).
- The voucher: the same record and number (journal 0001 is internal, no
  CAE), reset to draft, its customer written with its terms and fiscal
  position kept, posted again. Its receivable follows.
- What was applied to it:
  · a payment of another sale of the old customer (its sale link or that
    sale's name in the memo) goes back to him by the rule (models/
    imputacion.py); 129.87 (owner, 30/11): any other amount applied to this
    voucher follows the sale, by a traspaso (below);
  · the sale's own payment still in an open box: the same payment (number
    and entry) is the new customer's, this voucher first;
  · the driver's «a rendir» cash of a route not settled: the visit's sync
    voids it and makes it again for the new customer;
  · settled money (closed box, settled route, transfer, Mercado Pago) and a
    payment not linked to any sale: the payment is not touched; an internal «Traspaso entre clientes» entry
    moves what was applied, debit the old customer matched with that
    payment, credit the new one applied to this voucher first. Box and
    route totals do not move.
- The route stop and its pending claims show the new customer (related
  fields). A stop not visited on a route on the road: the user is told to
  warn the driver; `distri_editar_cliente_previa` tells it before.
"""
from odoo import Command, api, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .imputacion import imputar
from .pedido_link import ROUTE_REFRESH_HINT
from .reparto import _money
from .reparto_cliente import today_ar
from .venta_flexible_entrega import QUEDAN
from .venta_flexible_pago import RECEIVABLE, VIVO

TRASPASO_CODIGO = "TRCL"
TRASPASO_NOMBRE = "Traspaso entre clientes"
EN_RUTA = "El pedido ya está en la ruta de %s: avisale al repartidor que actualice la ruta."
# 129.87: the preview of the money, by where it goes (`_distri_editar_cliente_destino`)
DINERO = {
    "vuelve": "%s de %s es de otra venta: vuelve a la cuenta de %s.",
    "rendir": "%s de %s, a rendir por el repartidor, se hace de nuevo para %s.",
    "propio": "El cobro %s de %s pasa a %s, con el mismo número.",
    "traspaso": "%s de %s aplicado a esta venta pasa a %s con un traspaso entre clientes (el "
                "cobro, la caja y la ruta no cambian).",
}
# computed from the customer and following it; the rest of QUEDAN stays
SIGUEN = ("partner_invoice_id", "pricelist_id")


class AccountJournalTraspaso(models.Model):
    _inherit = "account.journal"

    @api.model
    def _distri_traspaso_journal(self, company):
        """«Traspaso entre clientes» of the company, created the first time."""
        Journal = self.sudo().with_context(active_test=False)
        return Journal.search([("code", "=", TRASPASO_CODIGO), ("company_id", "=", company.id)],
                              limit=1) or Journal.create({
            "name": TRASPASO_NOMBRE, "code": TRASPASO_CODIGO, "type": "general",
            "company_id": company.id})


class SaleOrderCliente(models.Model):
    _inherit = "sale.order"

    def _distri_editar_cliente_motivos(self, nuevo):
        """Why this sale does not go to `nuevo`; empty when it can."""
        order, motivos = self.sudo(), []
        journal = order._distri_editar_comprobante()[:1].journal_id
        if nuevo == order.partner_id.commercial_partner_id:
            motivos.append("La venta ya es de %s: el punto de entrega se elige entre sus "
                           "direcciones." % nuevo.name)
        elif nuevo.distri_generic_partner:
            motivos.append("%s es un cliente genérico: la venta se pasa a un cliente con su "
                           "propia cuenta." % nuevo.name)
        elif not nuevo.active:
            motivos.append("%s está archivado." % nuevo.name)
        elif nuevo.company_id and nuevo.company_id != order.company_id:
            motivos.append("%s es de otra empresa." % nuevo.name)
        if order._distri_tiene_devolucion():
            motivos.append("El pedido %s tiene una devolución o una nota de crédito: su cliente "
                           "no se cambia." % order.name)
        if "l10n_latam_use_documents" in journal._fields and journal.l10n_latam_use_documents:
            motivos.append("El comprobante del pedido %s es un documento fiscal: su cliente no se "
                           "cambia." % order.name)
        return motivos

    def _distri_editar_cliente_plan(self, cambios):
        """The new customer (a commercial partner), or None."""
        valor = (cambios or {}).get("cliente")
        if not valor:
            return None
        order = self.sudo()
        nuevo = self.env["res.partner"].sudo().browse(int(valor)).exists().commercial_partner_id
        if not nuevo:
            raise UserError("Ese cliente no existe: abrí la venta de nuevo.")
        motivos = order._distri_editar_cliente_motivos(nuevo)
        cobrado = cambios.get("cobrado")
        if cobrado is not None and float_compare(
                cobrado, order._distri_editar_foto()["cobrado"], precision_digits=2):
            motivos.append("Lo cobrado no se cambia junto con el cliente: cambiá primero el "
                           "cliente y después lo cobrado.")
        if motivos:
            raise UserError(motivos[0])
        return nuevo

    def _distri_editar_cliente_lista(self, nuevo):
        """The price list of `nuevo` for this sale's company, read as the
        system: a list hidden from the user (models/lista_oculta.py) must
        not fall back to the general one."""
        Lista = self.env["product.pricelist"].sudo().with_company(self.sudo().company_id)
        return Lista._get_partner_pricelist_multi(nuevo.ids).get(nuevo.id, Lista)

    def _distri_editar_cliente_ruta(self):
        """A stop not visited on a route on the road (owner, 30/11)."""
        stops = self.sudo().distri_stop_ids.filtered(
            lambda s: s.state == "pending" and s.route_kind != "depot"
            and s.route_id.state == "on_route")
        return [EN_RUTA % stop.route_id.driver_id.name for stop in stops[:1]]

    def distri_editar_cliente_previa(self, partner_id):
        """For the screen, before confirming: {"motivos": why not, "avisos":
        what the user has to know, "dinero": what money moves (129.87),
        "lista": the new customer's price list when it is another one}."""
        self.ensure_one()
        nuevo = self.env["res.partner"].sudo().browse(int(partner_id or 0)).exists()
        motivos = self._distri_editar_motivos() or (
            self._distri_editar_cliente_motivos(nuevo.commercial_partner_id) if nuevo
            else ["Ese cliente no existe."])
        avisos = self._distri_editar_cliente_ruta()
        if self._distri_on_driver_phone():
            avisos.append(ROUTE_REFRESH_HINT)
        # 129.87: the money that moves and the new customer's list
        lista = self._distri_editar_cliente_lista(nuevo.commercial_partner_id)
        return {"motivos": motivos, "avisos": avisos,
                "dinero": [] if motivos else self._distri_editar_cliente_dinero(nuevo),
                "lista": lista if lista and lista != self.sudo().pricelist_id
                else self.env["product.pricelist"]}

    @staticmethod
    def _distri_editar_cliente_aplicado(voucher):
        """{payment line: amount} applied to the voucher, oldest first."""
        aplicado = {}
        for partial in voucher.line_ids.filtered(
                lambda l: l.account_id.account_type == RECEIVABLE).matched_credit_ids.sorted("id"):
            aplicado[partial.credit_move_id] = aplicado.get(partial.credit_move_id, 0.0) \
                + partial.amount
        return aplicado

    def _distri_editar_cliente_destino(self, credito, pagos, viejo):
        """Where money applied to the voucher goes with the customer:
        "vuelve" (a payment of another sale of the old customer: back to
        him), "rendir" (the driver's «a rendir» cash: made again), "propio"
        (the sale's own payment in an open box: moved) or "traspaso" (any
        other amount applied to this voucher follows the sale: settled
        money, a payment not linked to any sale such as a transfer or
        Mercado Pago, or moved before by a traspaso; owner, 30/11)."""
        payment = credito.move_id.origin_payment_id
        if credito.journal_id.code == TRASPASO_CODIGO:
            return "traspaso"
        if payment not in pagos:
            return "vuelve" if self._distri_editar_de_otra_venta(payment, viejo) else "traspaso"
        if payment.distri_driver_cash_state == "a_rendir" \
                and payment.distri_driver_stop_id.route_id._distri_driver_cash_enabled():
            return "rendir"
        return "traspaso" if payment._distri_pago_rendido() else "propio"

    def _distri_editar_de_otra_venta(self, payment, viejo):
        """A payment clearly linked to another sale of `viejo`: its sale
        link, or that sale's name at the end of its memo (« · S00123»)."""
        otra = payment.distri_sale_order_id
        if not otra and payment:
            nombre = (payment.memo or "").rpartition(" · ")[2].strip()
            otra = self.env["sale.order"].sudo().search([
                ("name", "=", nombre), ("company_id", "=", self.company_id.id)],
                limit=1) if nombre else otra
        return bool(otra) and otra != self and otra.partner_id.commercial_partner_id == viejo

    def _distri_editar_cliente_dinero(self, nuevo):
        """129.87: what money moves, in words, before confirming."""
        order = self.sudo()
        voucher = order._distri_editar_comprobante()
        viejo, pagos = voucher.commercial_partner_id, order._distri_editar_pagos()
        textos = []
        for credito, monto in order._distri_editar_cliente_aplicado(voucher).items():
            if credito.parent_state != "posted":
                continue
            destino = order._distri_editar_cliente_destino(credito, pagos, viejo)
            textos.append(DINERO[destino] % (credito.move_id.name, _money(monto),
                                             viejo.name if destino == "vuelve" else nuevo.name))
        return textos

    def _distri_editar_cambiar_cliente(self, nuevo, plan):
        """The sale goes to `nuevo`, inside the writer's savepoint. Returns
        (the order lines changed, what the user is told)."""
        order = self.sudo()
        voucher = order._distri_editar_comprobante()
        viejo, zona = voucher.commercial_partner_id, order.distri_zona_id
        pagos = order._distri_editar_pagos()
        pagos.filtered(lambda p: not p.distri_sale_order_id).distri_sale_order_id = order
        aplicado = order._distri_editar_cliente_aplicado(voucher)
        order._distri_editar_desimputar()
        Partner = self.env["res.partner"]
        envio = plan["entrega"] or Partner.browse(nuevo.address_get(["delivery"])["delivery"])
        quedan = [order._fields[name] for name in QUEDAN
                  if name in order._fields and name not in SIGUEN]
        with self.env.protecting(quedan, order):
            order.with_context(update_delivery_shipping_partner=True, distri_pickup_zone=True,
                               distri_asignar_cliente=True).write({
                "partner_id": nuevo.id, "partner_shipping_id": envio.id,
                "partner_invoice_id": nuevo.address_get(["invoice"])["invoice"]})
        lista = order._distri_editar_cliente_lista(nuevo)
        if lista and lista != order.pricelist_id:
            # core refuses it on a confirmed order; the prices stay (owner, 30/11)
            order._write({"pricelist_id": lista.id})
            order.invalidate_recordset(["pricelist_id"])
        lines = [order._distri_editar_linea(*item) for item in plan["lineas"]]
        order._distri_editar_publicar(lines, plan["fecha"], {
            "partner_id": order.partner_invoice_id.id, "partner_shipping_id": envio.id,
            "fiscal_position_id": voucher.fiscal_position_id.id,
            "invoice_payment_term_id": voucher.invoice_payment_term_id.id})
        if plan["fecha"]:
            order._distri_editar_fechar(plan["fecha"])
        avisos = []
        for credito, monto in aplicado.items():
            credito = credito.exists()
            payment = credito.move_id.origin_payment_id
            if not credito or credito.parent_state != "posted":
                continue
            destino = order._distri_editar_cliente_destino(credito, pagos, viejo)
            if destino == "vuelve":
                imputar(self.env, credito, viejo,
                        payment.distri_sale_order_id._distri_editar_comprobante(),
                        order.company_id)
                avisos.append("%s de %s queda en la cuenta de %s." % (
                    credito.move_id.name, _money(monto), viejo.name))
            elif destino == "propio":
                avisos.append(order._distri_editar_cliente_pago(payment, nuevo, voucher))
            elif destino == "traspaso":
                avisos.append(order._distri_editar_traspaso(credito, monto, viejo, nuevo, voucher))
            # "rendir": the visit's sync below makes it again
        order.distri_stop_ids._distri_sync_driver_cash()
        order._distri_editar_visitas(plan["antes"]["total"])
        return lines, order._distri_editar_cliente_ruta() + avisos \
            + order._distri_editar_entrega_avisos(zona)

    def _distri_editar_cliente_pago(self, payment, nuevo, voucher):
        """The sale's own payment, still in an open box, is the new
        customer's: the same record, number and entry."""
        name = payment.name
        payment.action_draft()
        # its method and outstanding account stay (core would compute them again)
        quedan = [payment._fields[name] for name in ("payment_method_line_id",
                                                     "outstanding_account_id")]
        with self.env.protecting(quedan, payment):
            payment.partner_id = nuevo
        payment.with_context(distri_caja_no_instant=True).action_post()
        if payment.state not in VIVO or payment.name != name:
            raise UserError("El cobro %s no quedó confirmado con su número: no se cambió nada."
                            % name)
        payment._distri_aplicar(nuevo, propios=voucher)
        self.env["distri.caja.movimiento"].sudo().search(
            [("payment_id", "=", payment.id)]).partner_id = nuevo
        return "El cobro %s de %s pasó a %s." % (name, _money(payment.amount), nuevo.name)

    def _distri_editar_traspaso(self, credito, monto, viejo, nuevo, voucher):
        """Settled money: `monto` of the payment line `credito` goes from
        `viejo` to `nuevo` by an internal entry; the payment stays."""
        journal = self.env["account.journal"]._distri_traspaso_journal(self.company_id)
        etiqueta = "%s · %s · %s" % (TRASPASO_NOMBRE, self.name, credito.move_id.name)
        cuenta = voucher.line_ids.filtered(
            lambda l: l.account_id.account_type == RECEIVABLE)[:1].account_id
        move = self.env["account.move"].sudo().create({
            "move_type": "entry", "journal_id": journal.id, "date": today_ar(), "ref": etiqueta,
            "line_ids": [
                Command.create({"name": etiqueta, "account_id": credito.account_id.id,
                                "partner_id": viejo.id, "debit": monto}),
                Command.create({"name": etiqueta, "account_id": cuenta.id,
                                "partner_id": nuevo.id, "credit": monto})]})
        move.action_post()
        (credito + move.line_ids.filtered("debit")).reconcile()
        imputar(self.env, move.line_ids.filtered("credit"), nuevo, voucher, self.company_id,
                first_always=True)
        return "%s de %s pasó a %s con el %s %s." % (
            credito.move_id.name, _money(monto), nuevo.name, TRASPASO_NOMBRE.lower(), move.name)
