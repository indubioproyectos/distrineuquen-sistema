"""«Guías de encomiendas» (19.0.1.129.129, owner): administración's list of
every carrier guide (distri.parcel.guide, 129.128), one row per guide, with
the day, order, customer, town, number, who pays the shipping and the photo.

«Enviar por WhatsApp» opens the customer's chat (wa.me) with the parcel's
message, every guide number of that parcel and the order's personal link
(/p/<token>), where the customer downloads each guide. One message per
parcel: sending from any of its rows marks all of its guides as sent (who
and when), marks the parcel «Cliente avisado» as the older button did, and
leaves an internal note on the order. Without a WhatsApp on file it says so
and «Marcar enviada» records a guide sent by other means.

The older «Avisar por WhatsApp» of «Encomiendas despachadas» tells the
customer the same numbers, so it marks the guides sent too; the migration
does the same for the parcels already notified."""
from urllib.parse import quote

from odoo import api, fields, models
from odoo.exceptions import UserError

ADMIN_GROUP = "distri_pedido.grupo_administracion"
# 19.0.1.129.131: Sistemas sends them too (the /encomiendas audience)
SYSTEM_GROUP = "base.group_system"
SENT_HOW = [("whatsapp", "por WhatsApp"), ("other", "por otro medio")]
NO_WHATSAPP = ("%s no tiene WhatsApp cargado. Cargalo en el contacto, o mandale la guía por otro "
               "medio y tocá «Marcar enviada».")


def may_send_guides(user):
    """Who sends the guides: administración (gerencia implies it) and
    Sistemas, never a portal or public user (19.0.1.129.131)."""
    return bool(user) and not user.share and (
        user.has_group(ADMIN_GROUP) or user.has_group(SYSTEM_GROUP))


def _check_admin(env):
    if not (env.su or may_send_guides(env.user)):
        raise UserError("Solo administración y gerencia envían las guías.")


class DistriParcelGuideSend(models.Model):
    _inherit = "distri.parcel.guide"

    dispatched_at = fields.Datetime(related="parcel_id.dispatched_at", store=True,
                                    string="Despachada")
    partner_id = fields.Many2one(related="parcel_id.partner_id", store=True, string="Cliente")
    town = fields.Char(related="parcel_id.town", string="Ciudad")
    carrier_id = fields.Many2one(related="parcel_id.carrier_id", string="Transportista")
    payer = fields.Selection(related="parcel_id.payer", string="Paga el envío")
    remito = fields.Char(related="parcel_id.remito", string="Remito")
    wa_sent_at = fields.Datetime(string="Enviada al cliente", readonly=True, copy=False)
    wa_sent_by_id = fields.Many2one("res.users", string="Envió", readonly=True, copy=False)
    # 19.0.1.129.131: how the last send went (/encomiendas «Avisó X por WhatsApp»)
    wa_sent_how = fields.Selection(SENT_HOW, string="Cómo se envió", readonly=True, copy=False)
    wa_digits = fields.Char(string="WhatsApp del cliente", compute="_compute_wa_digits")

    @api.depends("parcel_id.partner_id")
    def _compute_wa_digits(self):
        for guide in self:
            guide.wa_digits = guide.sudo()._customer_wa_digits() or False

    def _customer_wa_digits(self):
        """The parcel's customer WhatsApp (the one the dispatch message
        uses), else the order's: the customer's phone, or the number typed on
        an order of the generic customer."""
        self.ensure_one()
        parcel = self.parcel_id
        if not parcel:
            return ""
        return parcel._whatsapp_digits() or (
            parcel.order_id._distri_wa_customer_number() if parcel.order_id else "")

    def _send_message(self):
        """The parcel's text (carrier, numbers, town, who pays) and the
        order's link to download the guides."""
        self.ensure_one()
        parcel = self.parcel_id
        several = len(parcel.guide_ids) > 1
        label = "Descargá las guías desde tu pedido:" if several else \
            "Descargá la guía desde tu pedido:"
        return "%s\n\n%s\n%s" % (parcel.message_text, label, parcel.order_id._distri_link_url())

    def action_send_whatsapp(self):
        """«Enviar por WhatsApp»: the chat with the message written."""
        _check_admin(self.env)
        self.ensure_one()
        guide = self.sudo()
        digits = guide._customer_wa_digits()
        if not digits:
            raise UserError(NO_WHATSAPP % (guide.partner_id.name or "El cliente"))
        url = "https://wa.me/%s?text=%s" % (digits, quote(guide._send_message()))
        guide._mark_sent("whatsapp")
        return {"type": "ir.actions.act_url", "url": url, "target": "new"}

    def action_mark_sent(self):
        """«Marcar enviada»: sent by other means (no WhatsApp on file)."""
        _check_admin(self.env)
        self.sudo()._mark_sent("other")
        return True

    def action_download(self):
        self.ensure_one()
        if not self.photo:
            raise UserError("Esta guía no tiene foto.")
        return {"type": "ir.actions.act_url", "target": "new",
                "url": "/web/content/distri.parcel.guide/%s/photo?download=true" % self.id}

    def _mark_sent(self, how):
        """Every guide of the parcels of `self` is sent now, by this user; a
        note on each order and the parcel «Cliente avisado». `how` is a
        SENT_HOW key."""
        now, user = fields.Datetime.now(), self.env.user
        how_text = dict(SENT_HOW)[how]
        for parcel in self.parcel_id:
            guides = parcel.guide_ids or self.filtered(lambda g: g.parcel_id == parcel)
            guides.write({"wa_sent_at": now, "wa_sent_by_id": user.id, "wa_sent_how": how})
            parcel._mark_notified()
            parcel.order_id.message_post(
                body="%s enviada al cliente %s por %s." % (
                    parcel._guide_numbers_text(), how_text, user.name),
                message_type="comment", subtype_xmlid="mail.mt_note")


class DistriParcelSent(models.Model):
    _inherit = "distri.parcel"

    def _mark_notified(self):
        """The older «Avisar por WhatsApp» tells the same guide numbers: its
        guides count as sent (the first time)."""
        result = super()._mark_notified()
        for parcel in self:
            parcel.guide_ids.filtered(lambda g: not g.wa_sent_at).write({
                "wa_sent_at": parcel.notified_at or fields.Datetime.now(),
                "wa_sent_by_id": (parcel.notified_by_id or self.env.user).id})
        return result
