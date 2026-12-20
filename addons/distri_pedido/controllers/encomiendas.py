"""«Encomiendas» on the design system (19.0.1.129.131, owner-approved mockup
«PantallaEncomiendas»): /encomiendas, one card per dispatched parcel
(distri.parcel) with its carrier guides (distri.parcel.guide, 129.128).

    /tablero (staff home)
      /encomiendas                     GET  the cards: ?estado= sin_avisar
                                            (default) | avisadas | todas,
                                            ?q= customer, order or guide
                                            number, ?dias= 1 | 7 (default)
                                            | 30, counters per estado
        /encomiendas/<parcel>/whatsapp POST «Enviar por WhatsApp»: the
                                            129.129 action (wa.me link,
                                            guides sent, «Cliente avisado»,
                                            note on the order); answers the
                                            wa.me URL (303, or JSON by fetch)
        /encomiendas/<parcel>/avisada  POST «Marcar avisada»: told by other
                                            means (129.129 «Marcar enviada»)
        /encomiendas/guia/<guide>      GET  the guide photo (?ancho=320 a
                                            thumbnail, ?descargar=1 as a file)

Same audience as Reparto › Encomiendas › Guías: administración (gerencia
implies it) plus Sistemas (models/encomienda_guias.py may_send_guides).
Everyone else gets 403 (the kit's branded page); a logged-out visitor the
login. Every POST carries the CSRF token like the other kit pages, and the
access is checked here and again by the model actions. Nothing here builds
a message or marks a guide: it calls the guide model's methods.
"""
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlencode

from werkzeug.exceptions import Forbidden, NotFound

from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from ..models.encomienda_guias import SENT_HOW, may_send_guides
from ..models.reparto import _money
from ..models.reparto_cliente import AR_TZ, today_ar
from .kit import kit_context, page_nav
from .tablero import wants_tablero

URL = "/encomiendas"
TEMPLATE = "distri_pedido.encomiendas_page"
ESTADOS = (("sin_avisar", "Sin avisar"), ("avisadas", "Avisadas"), ("todas", "Todas"))
DEFAULT_ESTADO = "sin_avisar"
# the date selector: days back from today (today included)
DIAS = ((1, "Hoy"), (7, "7 días"), (30, "30 días"))
DEFAULT_DIAS = 7
LIMIT = 200
THUMB_MAX = 640
PAYER_CHIPS = {"distri": ("Paga Distri", "info"), "customer": ("Paga el cliente en destino", "warn")}


def installed(env):
    """The page's template is loaded (the module was updated)."""
    return bool(env.ref(TEMPLATE, raise_if_not_found=False))


def may_open(user):
    return may_send_guides(user)


def _estado(value):
    return value if value in dict(ESTADOS) else DEFAULT_ESTADO


def _dias(value):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return DEFAULT_DIAS
    return value if value in dict(DIAS) else DEFAULT_DIAS


def _since_utc(dias):
    """The first instant (UTC, naive) of the day `dias - 1` days before today
    in Argentina."""
    first = today_ar() - timedelta(days=dias - 1)
    return datetime.combine(first, time.min, tzinfo=AR_TZ).astimezone(
        timezone.utc).replace(tzinfo=None)


def _local(moment):
    if not moment:
        return ""
    return moment.replace(tzinfo=timezone.utc).astimezone(AR_TZ).strftime("%d/%m %H:%M")


def _when(moment):
    """«hoy 11:20», «ayer 16:05» or «17/12 15:40» (Argentina)."""
    if not moment:
        return ""
    local = moment.replace(tzinfo=timezone.utc).astimezone(AR_TZ)
    days = (today_ar() - local.date()).days
    day = "hoy" if days == 0 else "ayer" if days == 1 else local.strftime("%d/%m")
    return "%s %s" % (day, local.strftime("%H:%M"))


def base_domain(env, dias, q=""):
    domain = [("company_id", "in", env.companies.ids), ("dispatched_at", "!=", False),
              ("dispatched_at", ">=", _since_utc(dias))]
    q = (q or "").strip()
    if q:
        domain += ["|", "|", "|", "|",
                   ("partner_id.name", "ilike", q), ("order_id.name", "ilike", q),
                   ("remito", "ilike", q), ("guide_number", "ilike", q),
                   ("guide_ids.guide_number", "ilike", q)]
    return domain


ESTADO_DOMAIN = {"sin_avisar": [("notified", "=", False)], "avisadas": [("notified", "=", True)],
                 "todas": []}


def guide_url(guide, **kw):
    return "%s/guia/%s%s" % (URL, guide.id, ("?" + urlencode(kw)) if kw else "")


def _who(parcel):
    """(user name, how, when) of the last notice: the guides' last send,
    else the parcel's «Cliente avisado»."""
    sent = parcel.guide_ids.filtered("wa_sent_at").sorted("wa_sent_at")[-1:]
    if sent:
        return (sent.wa_sent_by_id.name or "", dict(SENT_HOW).get(sent.wa_sent_how, ""),
                _local(sent.wa_sent_at))
    if parcel.notified:
        return parcel.notified_by_id.name or "", "", _local(parcel.notified_at)
    return "", "", ""


def parcel_card(parcel):
    """What one card shows (parcel read as sudo, after the access check)."""
    guides = [{"id": g.id, "number": g.guide_number or "Sin número", "photo": bool(g.photo),
               "thumb": guide_url(g, ancho=320), "full": guide_url(g),
               "download": guide_url(g, descargar=1)}
              for g in parcel.guide_ids]
    payer = PAYER_CHIPS.get(parcel.payer)
    if payer and parcel.payer == "distri" and parcel.cost:
        payer = ("%s · %s" % (payer[0], _money(parcel.cost)), payer[1])
    who, how, when = _who(parcel)
    first = parcel.guide_ids[:1]
    wa = bool(first._customer_wa_digits() if first else parcel._whatsapp_digits())
    return {
        "id": parcel.id,
        "customer": parcel.partner_id.name or "",
        "town": parcel.town or "",
        "order": parcel.remito or parcel.order_id.name or "",
        "dispatched": _when(parcel.dispatched_at),
        "carrier": parcel.carrier_id.name or "",
        "payer": payer,
        "driver": parcel.driver_id.name or "",
        "guides": guides,
        "downloads": [g for g in guides if g["photo"]],
        "whatsapp": wa,
        "notified": bool(parcel.notified),
        "who": who, "how": how, "when": when,
    }


def page_data(env, estado=DEFAULT_ESTADO, q="", dias=DEFAULT_DIAS):
    Parcel = env["distri.parcel"].sudo()
    base = base_domain(env, dias, q)
    counts = {key: Parcel.search_count(base + ESTADO_DOMAIN[key]) for key, _label in ESTADOS}
    parcels = Parcel.search(base + ESTADO_DOMAIN[estado], limit=LIMIT,
                            order="dispatched_at desc, id desc")
    return {
        "estado": estado, "q": q or "", "dias": dias,
        "estados": [{"key": k, "label": label, "n": counts[k],
                     "url": page_url(estado=k, q=q, dias=dias), "on": k == estado}
                    for k, label in ESTADOS],
        "dias_opts": [{"n": n, "label": label, "url": page_url(estado=estado, q=q, dias=n),
                       "on": n == dias} for n, label in DIAS],
        "cards": [parcel_card(p) for p in parcels],
        "more": counts[estado] > LIMIT,
    }


def page_url(estado=DEFAULT_ESTADO, q="", dias=DEFAULT_DIAS, **extra):
    params = {"estado": estado if estado != DEFAULT_ESTADO else "",
              "q": (q or "").strip(), "dias": dias if dias != DEFAULT_DIAS else ""}
    params.update(extra)
    query = urlencode({k: v for k, v in params.items() if v})
    return URL + ("?" + query if query else "")


class Encomiendas(http.Controller):

    def _check(self):
        user = request.env.user
        if not may_open(user):
            raise Forbidden()
        return user

    def _by_fetch(self):
        return request.httprequest.headers.get("X-Distri-Fetch") == "1"

    def _json(self, data, status=200):
        return request.make_json_response(data, status=status,
                                          headers=[("Cache-Control", "no-store")])

    def _parcel(self, parcel_id):
        parcel = request.env["distri.parcel"].sudo().browse(parcel_id).exists()
        if not parcel or parcel.company_id not in request.env.companies:
            raise NotFound()
        return parcel

    def _back(self, form):
        """The list the action was taken from (same filters)."""
        return page_url(estado=_estado(form.get("estado")), q=form.get("q") or "",
                        dias=_dias(form.get("dias")))

    def _answer(self, back, ok="", error="", url=""):
        if self._by_fetch():
            return self._json({"ok": not error, "message": ok, "error": error, "url": url},
                              status=400 if error else 200)
        if url and not error:
            return request.redirect(url, 303, local=False)
        sep = "&" if "?" in back else "?"
        return request.redirect(back + sep + urlencode({"error": error} if error else {"ok": ok}),
                                303)

    # ------------------------------------------------------------ page

    @http.route(URL, type="http", auth="user", methods=["GET"], sitemap=False)
    def page(self, estado="", q="", dias="", ok="", error="", **kw):
        user = self._check()
        env = request.env
        if not installed(env):
            return request.redirect("/odoo/action-distri_pedido.action_parcel_guide_send", 303)
        data = page_data(env, _estado(estado), (q or "")[:80], _dias(dias))
        values = {
            "dn": kit_context("cuentas_v2.css", "rendiciones_v2.css", "encomiendas.css",
                              "rendiciones_v2.js", "encomiendas.js"),
            "user": user,
            "e": data,
            "inicio": "/tablero" if wants_tablero(user) else (user._distri_landing() or "/tablero"),
            "nav": page_nav(env, "encomiendas"),
            "csrf_token": request.csrf_token(),
            "ok": ok[:300], "error": error[:300],
            "backend_url": "/odoo/action-distri_pedido.action_parcel_guide_send",
            "refresh_url": page_url(estado=data["estado"], q=data["q"], dias=data["dias"]),
        }
        html = env["ir.qweb"]._render(TEMPLATE, values)
        return request.make_response(html, headers=[
            ("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store")])

    # ------------------------------------------------------------ actions

    @http.route(URL + "/<int:parcel_id>/whatsapp", type="http", auth="user", methods=["POST"],
                sitemap=False)
    def send_whatsapp(self, parcel_id, **form):
        self._check()
        parcel = self._parcel(parcel_id)
        back = self._back(form)
        guide = parcel.guide_ids[:1]
        try:
            # as the user: the model checks the group again and records him
            action = (guide.with_env(request.env).action_send_whatsapp() if guide
                      else parcel.with_env(request.env).action_notify_whatsapp())
        except (UserError, AccessError) as exc:
            return self._answer(back, error=exc.args[0] if exc.args else str(exc))
        return self._answer(back, ok="Se abrió WhatsApp con el mensaje para %s." % (
            parcel.partner_id.name or "el cliente"), url=action["url"])

    @http.route(URL + "/<int:parcel_id>/avisada", type="http", auth="user", methods=["POST"],
                sitemap=False)
    def mark_notified(self, parcel_id, **form):
        self._check()
        parcel = self._parcel(parcel_id)
        back = self._back(form)
        try:
            if parcel.guide_ids:
                parcel.guide_ids.with_env(request.env).action_mark_sent()
            else:
                parcel.with_env(request.env).action_mark_notified()
        except (UserError, AccessError) as exc:
            return self._answer(back, error=exc.args[0] if exc.args else str(exc))
        return self._answer(back, ok="%s quedó avisada." % (
            parcel.partner_id.name or "La encomienda"))

    # ------------------------------------------------------------ photos

    @http.route(URL + "/guia/<int:guide_id>", type="http", auth="user", methods=["GET"],
                sitemap=False)
    def guide_photo(self, guide_id, ancho="", descargar="", **kw):
        self._check()
        guide = request.env["distri.parcel.guide"].sudo().browse(guide_id).exists()
        if not guide or not guide.photo or guide.parcel_id.company_id not in request.env.companies:
            raise NotFound()
        try:
            width = min(max(int(ancho), 64), THUMB_MAX) if ancho else 0
        except ValueError:
            width = 0
        number = "".join(c if c.isalnum() or c in "-_" else "_"
                         for c in (guide.guide_number or "encomienda-%s" % guide.id))
        stream = request.env["ir.binary"]._get_image_stream_from(
            guide, "photo", width=width, height=width)
        stream.download_name = "guia-%s.%s" % (
            number, "png" if stream.mimetype == "image/png" else "jpg")
        response = stream.get_response(as_attachment=bool(descargar))
        response.headers["Cache-Control"] = "private, max-age=600"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
