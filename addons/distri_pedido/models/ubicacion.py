"""19.0.1.129.105 («Ubicaciones», «Cómo llegar»): where each customer is.

One «Ubicación» per customer or delivery address (res.partner), in its own
table: the point, how sure it is (`confianza`) and where it came from. The
contact's own fields (`partner_latitude` / `partner_longitude`) are never
written by this module any more; a point already on a contact is read as a
confirmed location until it gets an «Ubicación» of its own.

The one resolver is `res.partner._distri_location()`. Everything that shows
or uses a customer's point asks it: the driver app payload (models/reparto.py),
the «Llegué» far flag (models/reparto_gps.py), the customer card of «Nueva
venta» and «Contactos». The links are built here, never on the phone:

    confianza   estado          colour   «Cómo llegar»
    alta        Confirmada      green    yes
    media       A confirmar     orange   yes
    baja        Dudosa          grey     yes
    a_elegir /  Sin ubicación   grey     disabled: search the address
    no point

The writers go through `distri.ubicacion._distri_set()`:

- a good visit (server rule, `_distri_auto_confirm`): «Llegué» and the close
  of a delivered visit, both with good accuracy and within 50 m of each
  other, confirm the location (alta) at the arrival point; a location
  already confirmed is never moved by it;
- the driver's «Confirmar ubicación» / «Usar dónde estoy» and the office's
  «Guardar como ubicación del cliente» and contact form: confirmed (alta);
- the seller's GPS in «Nueva venta» and the pin the customer sends from the
  order link: «A confirmar» (media), only when there is no location yet;
- 19.0.1.129.123: the «Enlace de Google Maps» of the contact form
  (models/enlace_mapa.py reads it): confirmed (alta), fuente «enlace_google»;
  `distri_maps_link_kind` remembers whether Google found the place by its
  address, which the customer card flags while the location still comes
  from that link;
- the one-time import of the location map (`_distri_import_rows`,
  scripts/ubicaciones/importar_clientes.py), idempotent.
"""
import math
from urllib.parse import quote, urlsplit

from odoo import api, fields, models

CONFIANZAS = [
    ("alta", "Alta"),
    ("media", "Media"),
    ("baja", "Baja"),
    ("a_elegir", "A elegir"),
]
ESTADOS = [
    ("confirmada", "Confirmada"),
    ("a_confirmar", "A confirmar"),
    ("dudosa", "Dudosa"),
    ("sin_ubicacion", "Sin ubicación"),
]
ESTADO_DE_CONFIANZA = {"alta": "confirmada", "media": "a_confirmar", "baja": "dudosa"}
# what the customer card says, by state
ROTULOS = {
    "confirmada": "Ubicación confirmada",
    "a_confirmar": "Ubicación a confirmar",
    "dudosa": "Ubicación dudosa",
    "sin_ubicacion": "Sin ubicación",
}
# the order of how sure: a writer never lowers a location
RANGO = {"a_elegir": 0, "baja": 1, "media": 2, "alta": 3}

# auto-confirmation by a good visit (owner, 03/12/2026)
AUTO_DISTANCE_M = 50
AUTO_ACCURACY_M = 30
DELIVERED = ("delivered_code", "delivered_no_code")
# 19.0.1.129.123: the location taken from the contact's Google Maps link
FUENTE_ENLACE = "enlace_google"
# partner types that are a place of their own (a shop): they never borrow
# the location of the customer above them
OWN_PLACE_TYPES = ("delivery", "other")


def has_point(lat, lng):
    """0/0 (an empty float field) is no point."""
    try:
        lat, lng = float(lat or 0.0), float(lng or 0.0)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(lat) and math.isfinite(lng)):
        return False
    return not (lat == 0 and lng == 0) and -90 <= lat <= 90 and -180 <= lng <= 180


def nav_url(lat, lng):
    """«Cómo llegar»: Google Maps turn-by-turn navigation, driving."""
    return ("https://www.google.com/maps/dir/?api=1&destination=%.6f,%.6f"
            "&travelmode=driving&dir_action=navigate" % (lat, lng))


def pin_url(lat, lng):
    """«Ver en el mapa»: only the pin, no route."""
    return "https://www.google.com/maps/search/?api=1&query=%.6f,%.6f" % (lat, lng)


def search_url(text):
    """No point: Google Maps searches the address text."""
    text = (text or "").strip()
    return ("https://www.google.com/maps/search/?api=1&query=%s" % quote(text)) if text else ""


def estado_de(confianza, lat, lng):
    if not has_point(lat, lng):
        return "sin_ubicacion"
    return ESTADO_DE_CONFIANZA.get(confianza, "sin_ubicacion")


class DistriUbicacion(models.Model):
    _name = "distri.ubicacion"
    _description = "Ubicación de cliente"
    _inherit = ["mail.thread"]
    _order = "write_date desc, id desc"
    _rec_name = "partner_id"

    partner_id = fields.Many2one("res.partner", string="Cliente / dirección de entrega",
                                 required=True, ondelete="cascade", index=True)
    latitude = fields.Float(string="Latitud", digits=(10, 7), tracking=True)
    longitude = fields.Float(string="Longitud", digits=(10, 7), tracking=True)
    confianza = fields.Selection(CONFIANZAS, string="Confianza", required=True,
                                 default="a_elegir", tracking=True)
    estado = fields.Selection(ESTADOS, string="Estado", compute="_compute_estado",
                              store=True, index=True)
    fuente = fields.Char(string="Fuente", tracking=True,
                         help="De dónde salió el punto: importacion:<fuente del mapa>, visita, "
                              "chofer, administracion, enlace_google, nueva_venta, cliente.")
    fecha = fields.Datetime(string="Última actualización", default=fields.Datetime.now)
    user_id = fields.Many2one("res.users", string="Quién", ondelete="set null")
    map_url = fields.Char(string="Ver en el mapa", compute="_compute_urls")
    nav_url = fields.Char(string="Cómo llegar", compute="_compute_urls")

    _partner_unique = models.Constraint(
        "unique(partner_id)", "Ese cliente ya tiene su ubicación: cambiala ahí.")

    @api.depends("confianza", "latitude", "longitude")
    def _compute_estado(self):
        for rec in self:
            rec.estado = estado_de(rec.confianza, rec.latitude, rec.longitude)

    @api.depends("latitude", "longitude")
    def _compute_urls(self):
        for rec in self:
            ok = has_point(rec.latitude, rec.longitude)
            rec.map_url = pin_url(rec.latitude, rec.longitude) if ok else False
            rec.nav_url = nav_url(rec.latitude, rec.longitude) if ok else False

    # ---------------------------------------------------------- writers

    @api.model
    def _distri_set(self, partner, lat, lng, confianza, fuente, user=None, only_if_better=False,
                    keep_confirmed=False):
        """Creates or updates the location of `partner`. `only_if_better`:
        never lowers how sure it is nor replaces a point by a worse one (the
        seller's GPS, the customer's pin). `keep_confirmed`: a confirmed
        location stays where it is (the auto-confirmation). Returns the
        record, or an empty recordset when nothing was written."""
        partner = partner.sudo()._distri_place() if partner else partner
        if not partner or not has_point(lat, lng):
            return self.browse()
        rec = self.sudo().search([("partner_id", "=", partner.id)], limit=1)
        current = partner._distri_location()
        if only_if_better and current["has_point"] and \
                RANGO.get(current["confianza"], 0) >= RANGO.get(confianza, 0):
            return self.browse()
        if keep_confirmed and current["estado"] == "confirmada":
            return self.browse()
        vals = {"latitude": float(lat), "longitude": float(lng), "confianza": confianza,
                "fuente": fuente, "fecha": fields.Datetime.now(),
                "user_id": user.id if user else False}
        if rec:
            rec.write(vals)
            return rec
        return self.sudo().create(dict(vals, partner_id=partner.id))

    @api.model
    def _distri_import_rows(self, rows, user=None):
        """The location map (clientes.json of 02/12/2026): one row per
        customer {id, lat, lng, confianza, fuente}. Idempotent: a row equal
        to its location is skipped. A location confirmed in the system (by a
        visit, a driver or the office) is never replaced by the file.
        Returns the counts."""
        counts = {"created": 0, "updated": 0, "same": 0, "kept": 0, "unknown": 0}
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        for row in rows:
            try:
                partner = Partner.browse(int(row.get("id"))).exists()
            except (TypeError, ValueError):
                partner = Partner.browse()
            if not partner:
                counts["unknown"] += 1
                continue
            lat, lng = row.get("lat"), row.get("lng")
            point = has_point(lat, lng)
            confianza = row.get("confianza") if point else "a_elegir"
            if confianza not in RANGO:
                confianza = "a_elegir"
            fuente = "importacion:%s" % (row.get("fuente") or "mapa")
            vals = {"latitude": float(lat) if point else 0.0,
                    "longitude": float(lng) if point else 0.0,
                    "confianza": confianza, "fuente": fuente}
            rec = self.sudo().search([("partner_id", "=", partner.id)], limit=1)
            if rec and not (rec.fuente or "").startswith("importacion:"):
                counts["kept"] += 1
                continue
            if not rec and has_point(partner.partner_latitude, partner.partner_longitude):
                # the point a person typed on the contact wins over the file
                counts["kept"] += 1
                continue
            if rec:
                same = (round(rec.latitude, 7) == round(vals["latitude"], 7)
                        and round(rec.longitude, 7) == round(vals["longitude"], 7)
                        and rec.confianza == confianza and rec.fuente == fuente)
                if same:
                    counts["same"] += 1
                    continue
                rec.write(dict(vals, fecha=fields.Datetime.now(),
                               user_id=user.id if user else False))
                counts["updated"] += 1
            else:
                self.sudo().with_context(mail_create_nolog=True).create(dict(
                    vals, partner_id=partner.id, fecha=fields.Datetime.now(),
                    user_id=user.id if user else False))
                counts["created"] += 1
        return counts


class ResPartnerUbicacion(models.Model):
    _inherit = "res.partner"

    distri_ubicacion_ids = fields.One2many("distri.ubicacion", "partner_id", string="Ubicación")
    # 19.0.1.129.123: the Google Maps link the office pasted on the contact form
    distri_maps_link = fields.Char(string="Enlace de Google Maps", copy=False)
    distri_maps_link_kind = fields.Selection(
        [("pin", "Punto exacto"), ("direccion", "Búsqueda por dirección")],
        string="Tipo de enlace", copy=False)

    def _distri_place(self):
        """The contact that owns the place: itself, or the customer above a
        contact that is not a shop of its own (a person of the customer)."""
        self.ensure_one()
        partner = self.sudo()
        if partner.parent_id and partner.type not in OWN_PLACE_TYPES:
            return partner.commercial_partner_id
        return partner

    def _distri_ubicacion(self):
        """The «Ubicación» record that answers for this contact: its own, or
        the customer's above it when the contact is not a place of its own."""
        self.ensure_one()
        Ubicacion = self.env["distri.ubicacion"].sudo()
        partner = self.sudo()
        rec = Ubicacion.search([("partner_id", "=", partner.id)], limit=1)
        place = partner._distri_place()
        if not rec and place != partner:
            rec = Ubicacion.search([("partner_id", "=", place.id)], limit=1)
        return rec

    def _distri_location(self):
        """THE location resolver. A dict:
        has_point, lat, lng (None without a point), confianza, estado,
        rotulo («Ubicación confirmada» …), fuente, fecha, por (who),
        nav_url («Cómo llegar»), map_url («Ver en el mapa»), search_url (the
        address in Google Maps, for a customer without a point)."""
        self.ensure_one()
        partner = self.sudo()
        rec = partner._distri_ubicacion() if partner.id else self.env["distri.ubicacion"]
        if rec:
            lat, lng, confianza = rec.latitude, rec.longitude, rec.confianza
            fuente, fecha, por = rec.fuente or "", rec.fecha, rec.user_id.name or ""
        elif has_point(partner.partner_latitude, partner.partner_longitude):
            # a point typed on the contact before 129.105: set by a person
            lat, lng, confianza = partner.partner_latitude, partner.partner_longitude, "alta"
            fuente, fecha = "contacto", partner.distri_location_date
            por = partner.distri_location_user_id.name or ""
        else:
            lat = lng = None
            confianza, fuente, fecha, por = "a_elegir", "", False, ""
        point = has_point(lat, lng)
        estado = estado_de(confianza, lat, lng)
        address = ", ".join(x for x in ((partner.street or "").strip(),
                                         (partner.city or "").strip()) if x)
        return {
            "has_point": point,
            "lat": round(float(lat), 6) if point else None,
            "lng": round(float(lng), 6) if point else None,
            "confianza": confianza if point else "a_elegir",
            "estado": estado,
            "rotulo": ROTULOS[estado],
            "fuente": fuente,
            "fecha": fecha,
            "por": por,
            "nav_url": nav_url(lat, lng) if point else "",
            "map_url": pin_url(lat, lng) if point else "",
            "search_url": search_url(address),
        }

    def _distri_location_points(self):
        """19.0.1.129.138: {partner.id: (lat, lng, estado)} for many contacts
        at once, the same answer as `_distri_location()` («has_point», «lat»,
        «lng», «estado»; lat/lng None without a point) with ONE search of
        «Ubicación» for all of them instead of up to two per contact (the
        /armado list asks it for every order of Neuquén on each refresh).
        Keep in step with `_distri_ubicacion` / `_distri_location`."""
        partners = self.sudo()
        places = {partner.id: partner._distri_place() for partner in partners}
        ids = set(partners.ids) | {place.id for place in places.values()}
        recs = {}
        # the model's order (newest first) = what search(limit=1) answers
        for rec in self.env["distri.ubicacion"].sudo().search([("partner_id", "in", list(ids))]):
            recs.setdefault(rec.partner_id.id, rec)
        out = {}
        for partner in partners:
            rec = recs.get(partner.id)
            place = places[partner.id]
            if not rec and place != partner:
                rec = recs.get(place.id)
            if rec:
                lat, lng, confianza = rec.latitude, rec.longitude, rec.confianza
            elif has_point(partner.partner_latitude, partner.partner_longitude):
                lat, lng, confianza = partner.partner_latitude, partner.partner_longitude, "alta"
            else:
                lat = lng = None
                confianza = "a_elegir"
            if has_point(lat, lng):
                out[partner.id] = (round(float(lat), 6), round(float(lng), 6),
                                   estado_de(confianza, lat, lng))
            else:
                out[partner.id] = (None, None, "sin_ubicacion")
        return out

    def _distri_location_card(self):
        """What a customer card shows (one row: label · Ver en el mapa ·
        Cómo llegar), for the templates and the JSON of «Nueva venta»."""
        loc = self._distri_location()
        return {"estado": loc["estado"], "rotulo": loc["rotulo"], "map_url": loc["map_url"],
                "nav_url": loc["nav_url"], "search_url": loc["search_url"]}

    def _distri_maps_link_card(self):
        """19.0.1.129.123: what the customer card shows of the pasted link:
        `url` («Abrir enlace de Google Maps», only a Google link) and `aviso`
        (the location still comes from a link Google found by address)."""
        from .enlace_mapa import KIND_DIRECCION, is_google_host, is_short_link, link_url
        self.ensure_one()
        partner = self.sudo()
        url = link_url(partner.distri_maps_link) if partner.distri_maps_link else ""
        if url and not (is_google_host(urlsplit(url).hostname) or is_short_link(url)):
            url = ""
        aviso = partner.distri_maps_link_kind == KIND_DIRECCION and \
            partner._distri_location()["fuente"] == FUENTE_ENLACE
        return {"url": url, "aviso": aviso}

    def _distri_has_location(self):
        """Overrides models/datos_entrega.py: through the resolver."""
        self.ensure_one()
        return self._distri_location()["has_point"]
