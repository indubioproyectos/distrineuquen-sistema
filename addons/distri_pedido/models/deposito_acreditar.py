"""19.0.1.129.92 (owner, 30/11/2026): a receipt uploaded at the depot
credits at once, like «Subir y acreditar» of /comprobantes.

Real case: a $ 112.500 transfer uploaded at the depot delivery stayed
«Esperando el reporte» until someone credited it by hand. Both depot upload
paths go through `_distri_depot_upload` (models/comprobantes_mostrador.py):

- «Entrega en depósito» › «Subir comprobante» (/deposito/entrega/<id>);
- «Mis comprobantes a reclamar» › «Subir» (/deposito/reclamar/<id>/subir,
  also the row of Inicio for the depot role).

After the upload, each NEW receipt (status «nuevo») of a real customer is
credited by the same call as /comprobantes (`_distri_upload_credit_now`,
models/subir_v126_1.py): the typed amount (the transfer of the visit, one
file) or the one read with high confidence; never raises. Its answer is the
page's message: «Acreditado: …», «Subido, falta confirmar …» (a warning
leaves it uploaded and pending; «Acreditar igual» from «Ver comprobante»),
or «Subido, pendiente: no se acreditó. …» (a defense, no amount).

Not credited here:
- a user without «Acreditar comprobantes» (`can_credit`): upload only, as
  before, «Subido, lo acredita administración.»;
- a repeated file («Ya estaba cargado»): nothing new, never a second credit
  (the card's own checks also refuse a receipt already credited or matched);
- the generic customer (no account).

Owner (Ale, 30/11): the uploader's own receipt is credited even when the
order's pending receipt has an OPEN charge at his name (expired «Lo manda
después»): blocking it only piles up receipts nobody credits. The credit
may close his own charge (`_distri_fulfil_for`); this replaces the 129.37
rule «his own upload does not close his charge» for this path only. A
charge closed by such a credit says in its chatter who credited it.

The driver app (photos of /reparto, models/comprobante_app.py) is not
touched: it follows the driver rule (`distri_pedido.acreditar_repartidor`).
"""
from odoo import api, models

from .acreditar import can_credit

DEPOT_NO_CREDIT_RIGHT = "Subido, lo acredita administración."
DEPOT_CHARGE_CLOSED = ("Cerrado al acreditar el comprobante subido en el depósito: lo acreditó "
                       "%s (%s).")
DEPOT_CONFIRM_HINT = ("Para acreditarlo igual: Comprobantes › Mis comprobantes, abrilo y tocá "
                      "«Acreditar».")


def depot_credit_text(results):
    """What the credit of the new receipts said, for the page's message:
    each distinct message once, the warnings of «aviso» after it."""
    parts = []
    for result in results:
        if result.get("status") != "nuevo" or not result.get("credit"):
            continue
        text = (result.get("message") or "").strip()
        if result["credit"] == "aviso":
            text = " ".join([text] + list(result.get("warnings") or []) + [DEPOT_CONFIRM_HINT])
        if text and text not in parts:
            parts.append(text)
    return " ".join(parts)


class WhatsappMessageDepotCredit(models.Model):
    _inherit = "distri.whatsapp.message"

    @api.model
    def _distri_depot_upload(self, order, files, amount=0.0, user=None):
        """The depot upload, then the credit of each new receipt (see the
        module docstring). Each result gains «credit» («acreditado»,
        «aviso», «pendiente» or "") and its «message»."""
        results = super()._distri_depot_upload(order, files, amount=amount, user=user)
        return self._distri_depot_credit(order, results)

    @api.model
    def _distri_depot_credit(self, order, results):
        order = order.sudo()
        partner = order.partner_id.commercial_partner_id
        user = self.env.user
        may_credit = can_credit(user)
        open_cases = self.env["distri.promised.transfer"].sudo().search([
            ("order_id", "=", order.id), ("charge_case_id.state", "=", "open"),
        ]).charge_case_id
        for result in results:
            result.setdefault("credit", "")
            if result.get("status") != "nuevo" or not partner or partner.distri_generic_partner:
                continue
            if not may_credit:
                result.update(credit="pendiente", message=DEPOT_NO_CREDIT_RIGHT)
            else:
                result.update(self.browse(result["id"])._distri_upload_credit_now(partner))
        for case in open_cases.filtered(lambda c: c.state == "closed"):
            case.message_post(body=DEPOT_CHARGE_CLOSED % (user.name, order.name))
        return results
