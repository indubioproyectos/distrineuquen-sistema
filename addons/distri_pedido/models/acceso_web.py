import re
import secrets

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Largo de la clave que se le manda al comercio por WhatsApp. Corta para que
# se pueda tipear en un celular, pero al azar: dura hasta el primer ingreso.
LARGO_CLAVE = 10
# Sin caracteres que se confunden al leerlos de una pantalla: l/1/I, O/0.
ALFABETO = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# 19.0.1.129.90 (owner): logins «distrineuquen-<n>», n from the Odoo Online
# code («ODOO-821») or the partner id.
LOGIN_PREFIJO = "distrineuquen-"
REF_ODOO = re.compile(r"^\s*odoo-(\d+)\s*$", re.IGNORECASE)


def clave_al_azar():
    return "".join(secrets.choice(ALFABETO) for _ in range(LARGO_CLAVE))


class ResUsersAcceso(models.Model):
    _inherit = "res.users"

    # Mientras este en True, el comercio no puede hacer nada mas que cambiar
    # la clave que le mandamos nosotros.
    distri_debe_cambiar_clave = fields.Boolean(
        string="Tiene que cambiar la contraseña", default=False, copy=False,
    )

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ["distri_debe_cambiar_clave"]


class ResPartnerAcceso(models.Model):
    _inherit = "res.partner"

    distri_usuario_id = fields.Many2one(
        "res.users", string="Acceso web", copy=False, readonly=True,
        help="El usuario con el que este comercio entra a la pagina.",
    )
    # Management decision of 29/09/2026: the hidden list (Distribuidoras and
    # the «Revendedor NN» lists, cigarettes included) is never public. Only a
    # logged-in customer whose company carries this flag sees it on /pedido
    # (controllers/main.py, _calcular_autorizado). Read on the commercial
    # partner, so every contact of the company inherits it. Only
    # Administración (and Gerencia, which implies it) can read or change it.
    distri_lista_oculta = fields.Boolean(
        string="Distribuidora / revendedor (lista oculta)", copy=False, tracking=True,
        groups="distri_pedido.grupo_administracion,base.group_system",
        help="Con la marca, el comercio que entra a la página con su usuario ve la "
             "lista oculta: su lista asignada (May farmacia y varios, Lista 2/3/4 o la de su "
             "revendedor) "
             "o, si tiene la General, la sección DISTRIBUIDORAS con precios «May» y "
             "los cigarrillos a presupuestar. Sin la marca ve solo la lista General.",
    )

    # 19.0.1.129.52 (owner): web access is managed only by the group
    # «Listas y accesos de distribuidores» (models/listas_distri.py), from
    # «Listas y accesos» (/listas) or the backend buttons. Every public
    # method checks it, so nobody else can call them through RPC.

    def _distri_login_web(self):
        """19.0.1.129.90 (owner): «distrineuquen-<n>», n being the number of
        the customer's Odoo Online code (ref «ODOO-821» -> 821) or, without
        one, its partner id."""
        self.ensure_one()
        socio = self.sudo().commercial_partner_id
        codigo = REF_ODOO.match(socio.ref or "")
        return "%s%s" % (LOGIN_PREFIJO, codigo.group(1) if codigo else socio.id)

    def _distri_login_ocupado(self, login, usuario=None):
        """The other user (active or not) whose login is `login`, if any."""
        return self.env["res.users"].sudo().with_context(active_test=False).search(
            [("login", "=", login), ("id", "!=", usuario.id if usuario else 0)], limit=1)

    def _distri_login_nuevo(self):
        """The login of the new user; refused with a clear message when
        another user already has it."""
        self.ensure_one()
        login = self._distri_login_web()
        ocupado = self._distri_login_ocupado(login)
        if ocupado:
            raise UserError(_("El usuario %(login)s ya lo tiene «%(otro)s»: no se creó nada.",
                              login=login, otro=ocupado.partner_id.name or ocupado.name))
        return login

    def _distri_nuevo_usuario_portal(self, login):
        """Portal user of this company with a random password nobody sees
        unless it is returned; it must change on the first login."""
        socio = self.sudo()
        clave = clave_al_azar()
        usuario = self.env["res.users"].sudo().with_context(
            no_reset_password=True, mail_create_nosubscribe=True,
        ).create({
            "name": socio.name,
            "login": login,
            "password": clave,
            "partner_id": socio.id,
            # portal, no interno: no ocupa licencia y no ve el backoffice
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])],
            "distri_debe_cambiar_clave": True,
        })
        socio.distri_usuario_id = usuario.id
        return usuario, clave

    def _distri_crear_acceso(self):
        """Creates the portal user. Returns (user, temporary password): the
        password is stored nowhere and must change on the first login."""
        from .listas_distri import check_listas
        check_listas(self.env)
        self.ensure_one()
        socio = self.sudo()
        if socio.distri_usuario_id:
            raise UserError(_("Este comercio ya tiene acceso web: %s")
                            % socio.distri_usuario_id.login)
        login = socio._distri_login_nuevo()
        usuario, clave = socio._distri_nuevo_usuario_portal(login)
        socio.message_post(body=_("Acceso web creado por %(quien)s: usuario %(login)s "
                                  "(tiene que cambiar la contraseña al entrar).",
                                  quien=self.env.user.name, login=login))
        return usuario, clave

    def _distri_regenerar_clave(self):
        """New temporary password; reactivates a deactivated access."""
        from .listas_distri import check_listas
        check_listas(self.env)
        self.ensure_one()
        socio = self.sudo()
        usuario = socio.distri_usuario_id.with_context(active_test=False)
        if not usuario:
            raise UserError(_("Este comercio todavía no tiene acceso web."))
        clave = clave_al_azar()
        estaba_activo = usuario.active
        usuario.write({"password": clave, "distri_debe_cambiar_clave": True, "active": True})
        socio.message_post(body=_("Contraseña del acceso web %(login)s regenerada por "
                                  "%(quien)s%(extra)s.", login=usuario.login,
                                  quien=self.env.user.name,
                                  extra="" if estaba_activo else _(" (acceso reactivado)")))
        return usuario, clave

    def _distri_desactivar_acceso(self):
        from .listas_distri import check_listas
        check_listas(self.env)
        self.ensure_one()
        socio = self.sudo()
        usuario = socio.distri_usuario_id.with_context(active_test=False)
        if not usuario:
            raise UserError(_("Este comercio todavía no tiene acceso web."))
        if not usuario.active:
            return False
        usuario.active = False
        socio.message_post(body=_("Acceso web %(login)s desactivado por %(quien)s.",
                                  login=usuario.login, quien=self.env.user.name))
        return True

    @api.model
    def _distri_migrar_usuarios_web(self):
        """19.0.1.129.90 (owner), idempotent: every active top-level customer
        with the hidden list gets a portal user with the «distrineuquen-<n>»
        login. An existing portal user is renamed (password and active or
        inactive kept); a customer without one gets a new user whose random
        password nobody sees (Gonzalo regenerates it and sends it from
        /listas/accesos). A login taken by another user is skipped."""
        Users = self.env["res.users"].sudo().with_context(active_test=False)
        resultado = {"creados": self.browse(), "renombrados": [], "inactivos": self.browse(),
                     "salteados": []}
        socios = self.sudo().search([("parent_id", "=", False), ("distri_lista_oculta", "=", True),
                                     ("distri_generic_partner", "=", False)], order="id")
        for socio in socios:
            login = socio._distri_login_web()
            usuario = socio.distri_usuario_id.with_context(active_test=False) or Users.search(
                [("share", "=", True), ("partner_id.commercial_partner_id", "=", socio.id)],
                order="active desc, id", limit=1)
            ocupado = socio._distri_login_ocupado(login, usuario)
            if ocupado:
                resultado["salteados"].append((socio, "el usuario %s ya lo tiene «%s» (id %s)" % (
                    login, ocupado.partner_id.name or ocupado.name, ocupado.id)))
                continue
            if not usuario:
                socio._distri_nuevo_usuario_portal(login)
                socio.message_post(body=_(
                    "Acceso web creado: usuario %(login)s. Falta mandarle la contraseña: "
                    "«Regenerar contraseña» en Listas y accesos › Accesos web.", login=login))
                resultado["creados"] |= socio
                continue
            if not usuario.share:
                resultado["salteados"].append((socio, "su acceso web %s es un usuario interno"
                                               % usuario.login))
                continue
            socio.distri_usuario_id = usuario.id
            if usuario.active and usuario.login != login:
                # 30/11 (owner): an active customer keeps the login and
                # password he already uses (e.g. «marroni»); only new users
                # and unused (inactive) ones take the new format
                resultado.setdefault("conservados", []).append((socio, usuario.login))
                continue
            if usuario.login != login:
                anterior = usuario.login
                usuario.login = login
                socio.message_post(body=_(
                    "Usuario del acceso web cambiado de %(antes)s a %(login)s (la contraseña "
                    "sigue igual).", antes=anterior, login=login))
                resultado["renombrados"].append((socio, anterior))
            if not usuario.active:
                resultado["inactivos"] |= socio
        return resultado

    def action_crear_acceso_web(self):
        """Le crea el usuario de portal al comercio y devuelve la clave.

        La clave NO se guarda en ningun lado: se muestra una sola vez para
        que el administrador la mande por WhatsApp. Si se pierde, se
        regenera con el otro boton.
        """
        usuario, clave = self._distri_crear_acceso()
        return self._avisar_clave(usuario.login, clave)

    def action_regenerar_clave_web(self):
        usuario, clave = self._distri_regenerar_clave()
        return self._avisar_clave(usuario.login, clave)

    def action_desactivar_acceso_web(self):
        self._distri_desactivar_acceso()
        return True

    def _distri_texto_whatsapp(self, login, clave):
        return ("Hola! Ya tenés acceso a los precios de Distri Neuquén en la página.\n"
                "Usuario: %s\nContraseña: %s\n"
                "La primera vez que entres te va a pedir que elijas una contraseña nueva."
                % (login, clave))

    def _distri_link_whatsapp(self, texto):
        """wa.me link with the message for the customer's WhatsApp (or
        phone), or "" when it has no readable number."""
        from urllib.parse import quote
        from .ar_phone import normalize_whatsapp, only_digits
        socio = self.sudo().commercial_partner_id
        for valor in (socio.distri_whatsapp, socio.phone):
            try:
                numero = normalize_whatsapp(valor)
            except ValueError:
                numero = False
            if numero:
                return "https://wa.me/%s?text=%s" % (only_digits(numero), quote(texto))
        return ""

    def _avisar_clave(self, login, clave):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Acceso web de %s") % self.name,
                "message": _(
                    "Usuario: %(login)s\nContraseña: %(clave)s\n\n"
                    "Mandásela por WhatsApp. No queda guardada en ningún lado: "
                    "si se pierde, regenerala.",
                    login=login, clave=clave,
                ),
                "sticky": True,
                "type": "warning",
            },
        }
