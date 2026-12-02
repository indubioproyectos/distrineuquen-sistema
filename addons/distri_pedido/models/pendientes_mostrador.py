"""19.0.1.129.101 (owner, 02/12; S00683: $ 380.700 in cash approved on 01/12
and without any record until the next day): the counter sales nobody
finished, for the warning of the caja closing (/caja/cierre, models/caja.py
close_session). One definition, `sale.order._distri_pendientes_mostrador()`.

Listed, for the whole company (a sale somebody else left open must be seen by
whoever closes):

    sin_armar     confirmed, not packed (pendiente or en_armado), confirmed
                  more than SIN_ARMAR_HORAS ago
    sin_entregar  packed, waiting at the depot. «Lo voy a retirar» only when
                  it was confirmed before today (he may come another day)
    no_pago       delivered at the depot today with «No pagó nada» and its
                  voucher still owing (information)

In every kind: a real customer, not a customer's web order (`distri_wa_state`
«direct»: those wait for their route), not «Ya entregado», not sent or
waiting to be sent by parcel, and on no route (every visit, if any, came
back undelivered and unloaded: the rule of the depot delivery,
controllers/deposito.py deliverable_domain).

It only reads. It never blocks the closing and never touches what the caja
expects, counts or its difference: the cashier ticks «Ya lo vi» and the
closing note names what was pending.
"""
from datetime import datetime, time, timedelta

from odoo import api, fields, models

from .reparto import _money
from .reparto_cliente import today_ar
from .semaforo import AR_TZ, UTC

SIN_ARMAR_HORAS = 2
LIMITE = 40
SIN_ARMAR, SIN_ENTREGAR, NO_PAGO = "sin_armar", "sin_entregar", "no_pago"


def _cuando(moment):
    from ..controllers.revisar import cuando
    return cuando(moment) if moment else ""


class SaleOrderPendientesMostrador(models.Model):
    _inherit = "sale.order"

    @api.model
    def _distri_pendientes_mostrador_domain(self, company=None):
        """What every unfinished counter sale shares (see the module
        docstring)."""
        company = company or self.env.company
        return [
            ("company_id", "=", company.id), ("state", "=", "sale"),
            ("partner_id.distri_generic_partner", "=", False),
            "|", ("distri_wa_state", "=", False), ("distri_wa_state", "!=", "direct"),
            ("distri_entregado_fuera", "=", False),
            ("distri_parcel_dispatched", "=", False), ("distri_encomienda", "=", False),
            ("distri_stop_ids", "not any", ["|", ("state", "!=", "not_delivered"),
                                            ("unloaded", "=", False)]),
        ]

    @api.model
    def _distri_pendientes_mostrador(self, company=None, now=None):
        """The unfinished counter sales, oldest first: [{id, name, cliente,
        total, kind, texto, linea, ver}]. `linea` is the whole line of the
        warning and of the closing note."""
        company = company or self.env.company
        now = now or fields.Datetime.now()
        today = now.replace(tzinfo=UTC).astimezone(AR_TZ).date() if now else today_ar()
        midnight = datetime.combine(today, time.min, tzinfo=AR_TZ).astimezone(UTC).replace(
            tzinfo=None)
        Order = self.sudo()
        base = self._distri_pendientes_mostrador_domain(company)
        sin_armar = Order.search(base + [
            ("distri_armado", "in", ("pendiente", "en_armado")),
            ("date_order", "<=", now - timedelta(hours=SIN_ARMAR_HORAS)),
        ], order="date_order, id", limit=LIMITE)
        sin_entregar = Order.search(base + [
            ("distri_armado", "=", "armado"),
            "|", ("distri_entrega", "!=", "retira"), ("date_order", "<", midnight),
        ], order="date_order, id", limit=LIMITE)
        stops = self.env["distri.route.stop"].sudo().search([
            ("route_id.kind", "=", "depot"), ("route_id.date", "=", today),
            ("route_id.company_id", "=", company.id), ("state", "=", "not_paid"),
            ("order_id.state", "=", "sale"),
        ], order="id")
        no_pago = stops.order_id.filtered(lambda o: o._distri_pendiente_debe() > 0.005)
        rows = []
        for kind, orders in ((SIN_ARMAR, sin_armar), (SIN_ENTREGAR, sin_entregar),
                             (NO_PAGO, no_pago)):
            rows += [order._distri_pendiente_fila(kind) for order in orders]
        return rows

    def _distri_pendiente_debe(self):
        self.ensure_one()
        return sum(self.invoice_ids.filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted").mapped(
                "amount_residual"))

    def _distri_pendiente_fila(self, kind):
        self.ensure_one()
        facturas = self.invoice_ids.filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted")
        cobrada = bool(facturas) and self._distri_pendiente_debe() <= 0.005
        if kind == SIN_ARMAR:
            texto = "sin armar ni cobrar"
            if self.distri_armado == "en_armado":
                texto = "la está armando %s" % (self.distri_armador_id.name or "alguien")
        elif kind == SIN_ENTREGAR:
            texto = "armada, sin entregar%s" % (" (ya cobrada)" if cobrada else " ni cobrar")
        else:
            texto = "entregada hoy · no pagó"
        cliente = self.partner_id.commercial_partner_id.name or self.partner_id.name or ""
        quien = self.user_id.name or self.create_uid.name or ""
        partes = [self.name, cliente, _money(self.amount_total),
                  "confirmada %s%s" % (_cuando(self.date_order), " por %s" % quien if quien else ""),
                  texto]
        return {
            "id": self.id, "name": self.name, "cliente": cliente,
            "total": _money(self.amount_total), "kind": kind, "texto": texto,
            # 19.0.1.129.102: its button reads «Entregar», not «Cobrar»
            "cobrada": kind == SIN_ENTREGAR and cobrada,
            "linea": " · ".join(p for p in partes if p),
            "ver": "/pedidos/%s" % self.id,
        }
