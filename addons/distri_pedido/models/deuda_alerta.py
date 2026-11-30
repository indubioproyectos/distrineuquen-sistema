"""19.0.1.129.80 (owner + user group): the customer's debt where the sale
is decided, the «sirena roja».

- `deuda_alerta(env, partner)`: what the screens show of a customer's
  debt. The amount is res.partner._distri_account_balance (Odoo plus the
  imported history, unapplied payments already netted, provisional returns
  subtracted), so a customer who paid and whose payment is not applied yet
  is not red. The open documents and the oldest one come from «Deudores»
  (models/deudores.py debtor_balances, FIFO, the same balance). Nothing red
  at zero or in favour: «Al día» / «A favor $ X».
- «Reclamar por WhatsApp»: wa.me to the customer's WhatsApp with the text
  of «Ajustes de deuda» (`PARAM_RECLAMO_TEXTO`, placeholders {cliente}
  {importe} {comprobantes} {desde} {empresa}; anything else stays as
  written).
- «Aprobar solo pedidos sin deuda» (`PARAM_APROBAR_SIN_DEUDA`, default ON):
  sale.order._distri_aprobar_sin_deuda, called by /pedido when an order
  arrives (controllers/main.py enviar): a customer at zero or in favour is
  confirmed as «Aprobar» does, with «Aprobado solo: sin deuda» in the
  chatter. Anything that would stop «Aprobar» (generic customer, held,
  waiting for the WhatsApp, AgilPedido lines, the WhatsApp question) or a
  line without a price leaves it waiting, as before.

19.0.1.129.81: `tiene_cuenta` (None or who and when) and `cuenta_url`
(mark / unmark) while the customer owes: «Tiene cuenta», record only
(models/tiene_cuenta.py); nothing here reads it.

Who sees it: the daily roles (vendedor, administración, gerencia, cajero,
Sistemas), never packers nor drivers. The aggregate «Total a cobrar» of
19.0.1.129.55 is not touched (models/cuentas_app.py ve_total_deuda).
"""
import logging
from urllib.parse import quote

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .deposito import ADMIN_GROUP
from .deudores import DEBT_EPSILON, debtor_balances
from .reparto import _money

_logger = logging.getLogger(__name__)

PARAM_APROBAR_SIN_DEUDA = "distri_pedido.aprobar_sin_deuda"
PARAM_RECLAMO_TEXTO = "distri_pedido.deuda_reclamo_texto"
ON_VALUES = ("1", "true", "yes", "si", "sí", "on")
TEXTO_RECLAMO = (
    "¡Hola {cliente}! ¿Cómo estás? Te escribimos de {empresa}. Te recordamos que en tu cuenta "
    "tenés un saldo pendiente de {importe} ({comprobantes}, el más antiguo del {desde}). "
    "Cuando puedas, avisanos cómo lo querés abonar. Si ya lo pagaste, mandanos el comprobante "
    "así lo registramos. ¡Muchas gracias!")
NOTA_APROBADO = "Aprobado solo: sin deuda (saldo %s)."
VE_DEUDA_GROUPS = ("distri_pedido.grupo_vendedor", "distri_pedido.grupo_administracion",
                   "distri_pedido.grupo_cajero", "base.group_system")


def ve_deuda(user):
    """The daily roles see a customer's debt; packers and drivers do not."""
    return bool(user) and not user.share and not user._is_public() and any(
        user.has_group(g) for g in VE_DEUDA_GROUPS)


def aprobar_sin_deuda_on(env):
    value = env["ir.config_parameter"].sudo().get_param(PARAM_APROBAR_SIN_DEUDA)
    if value is None or value is False:
        return True  # default ON
    return str(value).strip().lower() in ON_VALUES


def texto_reclamo(env):
    value = env["ir.config_parameter"].sudo().get_param(PARAM_RECLAMO_TEXTO) or ""
    return value.strip() or TEXTO_RECLAMO


def _comprobantes(n):
    return "1 comprobante" if n == 1 else "%s comprobantes" % n


def _fill(texto, valores):
    """Only the known placeholders: a stray brace in the setting stays."""
    for key, value in valores.items():
        texto = texto.replace("{%s}" % key, value)
    return texto


def deuda_alerta(env, partner, saldo=None):
    """What the screens show of the customer's debt (a dict), or None for
    no customer. `saldo` (already computed) skips the balance query."""
    from .ar_phone import wa_digits
    from .tiene_cuenta import CUENTA_URL, marca_tiene_cuenta
    cliente = partner.sudo().commercial_partner_id
    if not cliente or cliente.distri_generic_partner:
        return None
    if saldo is None:
        saldo = cliente._distri_account_balance()
    saldo = round(saldo or 0.0, 2)
    resultado = {"estado": "al_dia", "saldo": saldo, "importe": _money(abs(saldo)),
                 "comprobantes": 0, "desde": "", "detalle": "", "mensaje": "", "wa_url": "",
                 "sin_whatsapp": False, "tiene_cuenta": None, "cuenta_url": ""}
    if saldo < -DEBT_EPSILON:
        resultado["estado"] = "a_favor"
    if saldo <= DEBT_EPSILON:
        return resultado
    data = debtor_balances(env, cliente)[cliente.id]
    n = data.get("owed_count") or 0
    desde = data.get("oldest_owed")
    desde_txt = desde.strftime("%d/%m/%Y") if desde else ""
    detalle = [_comprobantes(n) + (" abierto" if n == 1 else " abiertos")] if n else []
    if desde_txt:
        detalle.append("el más antiguo del %s" % desde_txt)
    mensaje = _fill(texto_reclamo(env), {
        "cliente": cliente.name or "", "importe": _money(saldo), "comprobantes": _comprobantes(n),
        "desde": desde_txt or "-", "empresa": env.company.name or ""})
    digitos = ""
    for value in (cliente.distri_whatsapp, cliente.phone):
        digitos = wa_digits(value)
        if digitos:
            break
    resultado.update({
        "estado": "debe", "comprobantes": n, "desde": desde_txt, "detalle": " · ".join(detalle),
        "mensaje": mensaje, "sin_whatsapp": not digitos,
        "wa_url": "https://wa.me/%s?text=%s" % (digitos, quote(mensaje)) if digitos else "",
        # 19.0.1.129.81: «Tiene cuenta», record only (models/tiene_cuenta.py)
        "tiene_cuenta": marca_tiene_cuenta(cliente), "cuenta_url": CUENTA_URL % cliente.id,
    })
    return resultado


class SaleOrderAprobarSinDeuda(models.Model):
    _inherit = "sale.order"

    def _distri_aprobar_sin_deuda(self):
        """«Aprobar solo pedidos sin deuda»: confirms the quotations whose
        customer is at zero or in favour, as «Aprobar» (action_confirm with
        the WhatsApp question). Never raises: an order that cannot be
        approved alone waits, as before. Returns True when all were."""
        if not aprobar_sin_deuda_on(self.env):
            return False
        aprobados = 0
        for order in self.sudo():
            if order.state not in ("draft", "sent") or order._distri_kit_bloqueo_aprobar():
                continue
            if any(l.price_unit <= 0 for l in order.order_line if not l.display_type):
                continue
            if order._distri_kit_pide_whatsapp():
                continue
            saldo = order.partner_id.commercial_partner_id._distri_account_balance()
            if saldo > DEBT_EPSILON:
                continue
            try:
                with self.env.cr.savepoint():
                    result = order.with_context(distri_wa_ask=True).action_confirm()
                    if isinstance(result, dict) or order.state != "sale":
                        raise UserError("no se confirmó")
            except (UserError, ValidationError) as exc:
                _logger.info("%s: not approved alone (%s)", order.name, exc)
                order.invalidate_recordset()
                continue
            order.message_post(body=NOTA_APROBADO % _money(saldo))
            aprobados += 1
        return bool(self) and aprobados == len(self)


class DistriDeudaConfig(models.TransientModel):
    """«Ajustes de deuda»: the auto-approval switch and the claim text."""
    _name = "distri.deuda.config"
    _description = "Ajustes de deuda"

    aprobar_sin_deuda = fields.Boolean(
        string="Aprobar solo pedidos sin deuda",
        default=lambda self: aprobar_sin_deuda_on(self.env),
        help="Activado: un pedido de la página o de un vendedor cuyo cliente está al día o a "
             "favor se aprueba solo y pasa al armado. Con deuda espera la aprobación, como "
             "siempre.")
    reclamo_texto = fields.Text(
        string="Mensaje de «Reclamar por WhatsApp»",
        default=lambda self: texto_reclamo(self.env),
        help="Se completa con {cliente}, {importe}, {comprobantes}, {desde} y {empresa}. Se "
             "puede cambiar antes de mandarlo.")

    @api.model
    def _distri_check(self):
        if not (self.env.su or self.env.user.has_group(ADMIN_GROUP)):
            raise UserError("Solo administración o gerencia cambian este ajuste.")

    def action_save(self):
        self.ensure_one()
        self._distri_check()
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(PARAM_APROBAR_SIN_DEUDA, "1" if self.aprobar_sin_deuda else "0")
        texto = (self.reclamo_texto or "").strip()
        params.set_param(PARAM_RECLAMO_TEXTO, "" if texto == TEXTO_RECLAMO else texto)
        return {"type": "ir.actions.act_window_close"}
