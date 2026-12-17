"""«Ruta sugerida», phase 2 (owner-approved 17/12/2026): the route map and
administración's screen per route (/rutas/recorrido/<id>,
controllers/recorrido.py, views/recorrido_app.xml, static/src/rutas/).

- The map: the depot, the places numbered in the suggested order and the
  OSRM line by street between them. Stops without a usable point are listed
  apart («sin ubicación»), never guessed. The same grouping as the driver's
  screen (phase 1, models/ruta_sugerida.py `_distri_ruta_places`): one place
  per point, all the route's parcels one stop at the ETON terminal.
- Administración and gerencia (PLANNING_GROUP) may change the order while the
  route is at the depot («Asignada»): by drag or up/down, or «Recalcular»
  from OSRM. «Guardar orden» stores it per stop (distri.route.stop
  plan_position) and notes who did it in the route's chatter. From then on
  the driver's «Ruta sugerida» shows that order (`plan_order` in
  ruta_sugerida.py) instead of the solver's. It stays a suggestion: his list
  is never touched (R4, rutas-diagnostico-2026-12-13).
- Once the route left («En reparto» or later) the order is read-only and the
  screen adds the plan against the real visits: the order of the «Llegué» /
  visit marks with their times, the GPS marks as a line, planned and real km
  and minutes, and the places visited out of the planned order (those off
  the longest run that kept the planned order). Read-only; no scoring.
- With OSRM down the list still shows, without the line or the km, and the
  screen says so.
"""
from datetime import timezone

from odoo import fields, models
from odoo.exceptions import AccessError, UserError

from .planificacion import PLANNING_GROUP, day_text
from .reparto import ROUTE_STATES
from .reparto_cliente import AR_TZ, today_ar
# OSRM through the module (one place to mock it in the tests)
from . import ruta_sugerida as rs
from .ruta_sugerida import (
    GPS_MAX_ACCURACY_M, UNREACHABLE_S, OsrmError, _clean, duration_text, evaluate, hhmm, is_open,
    plan_order, solve,
)
from .ubicacion import has_point

OSRM_DOWN = ("El servidor de mapas no responde: se muestra la lista sin el recorrido por calle "
             "ni los km. Probá de nuevo en un rato.")
LINE_DOWN = "No se pudo dibujar el recorrido por calle. Los km y los minutos están calculados."
NOT_YOURS = "Solo administración y gerencia."
LEFT = "La ruta ya salió: el orden queda como estaba."
# a planning day without a departure time yet: the clock the solver assumes
DEFAULT_START_MIN = 9 * 60
# GPS marks drawn as the real line (the app records 4 moments per stop)
TRACK_MAX = 120
# the basemap: OpenStreetMap's own tiles by default (free, no key; the
# page greys them down to a quiet background). Parameters, so the company can
# point it at its own tile server later without a code change.
PARAM_TILES = "distri_pedido.mapa_teselas_url"
PARAM_TILES_CREDIT = "distri_pedido.mapa_teselas_atribucion"
DEFAULT_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
DEFAULT_TILES_CREDIT = "© colaboradores de OpenStreetMap"
STATE_CHIPS = {"draft": "neutral", "on_route": "", "closed": "ok", "settled": "ok"}


def longest_kept(ranks):
    """Indices of `ranks` on one longest strictly increasing run (not
    contiguous): the visits that kept the planned order. The rest were
    visited out of it. Ties go to the earliest visits."""
    n = len(ranks)
    if not n:
        return set()
    best, prev = [1] * n, [-1] * n
    for i in range(n):
        for j in range(i):
            if ranks[j] < ranks[i] and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    i = max(range(n), key=lambda k: (best[k], -k))
    kept = set()
    while i >= 0:
        kept.add(i)
        i = prev[i]
    return kept


def _ar(moment):
    return moment.replace(tzinfo=timezone.utc).astimezone(AR_TZ) if moment else None


def _clock(moment):
    local = _ar(moment)
    return local.strftime("%H:%M") if local else ""


def _minute_of_day(moment):
    local = _ar(moment)
    return local.hour * 60 + local.minute + local.second / 60.0


def km_text(meters):
    """«12,3 km», Argentine decimals."""
    return ("%.1f km" % (meters / 1000.0)).replace(".", ",")


class DistriRouteStopPlan(models.Model):
    _inherit = "distri.route.stop"

    plan_position = fields.Integer(
        string="Orden sugerido", readonly=True, copy=False,
        help="Lugar en el orden de visita que guardó administración (0: sin orden guardado). "
             "Lo ve el repartidor en «Ruta sugerida»; su lista no cambia.")


class DistriRoutePlan(models.Model):
    _inherit = "distri.route"

    plan_saved_at = fields.Datetime(string="Orden sugerido guardado el", readonly=True, copy=False)
    plan_saved_by_id = fields.Many2one("res.users", string="Orden sugerido guardado por",
                                       readonly=True, copy=False)

    # ------------------------------------------------------------ access

    def _distri_plan_check(self):
        """Server-side rule of the screen: administración or gerencia, a
        delivery route of one of the user's companies."""
        self.ensure_one()
        user = self.env.user
        if user.share or not user.has_group(PLANNING_GROUP):
            raise AccessError(NOT_YOURS)
        if self.kind != "route" or self.company_id not in self.env.companies:
            raise UserError("No se encontró la ruta.")

    def _distri_plan_editable(self):
        return self.state == "draft"

    def _distri_plan_tiles(self):
        get = self.env["ir.config_parameter"].sudo().get_param
        url = (get(PARAM_TILES) or DEFAULT_TILES).strip()
        if not url.startswith("https://"):
            url = DEFAULT_TILES
        return {"url": url, "credit": (get(PARAM_TILES_CREDIT) or DEFAULT_TILES_CREDIT).strip()}

    # ------------------------------------------------------------ positions

    def _distri_plan_positions(self, places):
        """The saved position of each place (the lowest of its stops), None
        for a place with no saved position. Used by the driver's screen too."""
        out = []
        for place in places:
            saved = [s.plan_position for s in place["stops"] if s.plan_position]
            out.append(min(saved) if saved else None)
        return out

    def _distri_plan_start_min(self):
        if self.departed_at:
            return _minute_of_day(self.departed_at)
        if self.date == today_ar():
            return max(self._distri_ruta_now(), DEFAULT_START_MIN)
        return DEFAULT_START_MIN

    # ------------------------------------------------------------ the view

    def _distri_plan_header(self):
        stops = self.sudo().stop_ids
        towns = []
        for stop in stops:
            if stop.is_parcel:
                continue
            town = stop.partner_id._distri_town()
            if town and town not in towns:
                towns.append(town)
        saved = ""
        if self.plan_saved_at:
            saved = "Orden guardado por %s, %s %s" % (
                self.plan_saved_by_id.name or "administración",
                _ar(self.plan_saved_at).strftime("%d/%m"), _clock(self.plan_saved_at))
        return {
            "id": self.id,
            "title": self._planning_title(),
            "driver": self.driver_id.name or "Sin repartidor",
            "day": day_text(self.date),
            "date_iso": fields.Date.to_string(self.date) if self.date else "",
            "towns": " · ".join(towns),
            "state": self.state,
            "state_label": dict(ROUTE_STATES).get(self.state, ""),
            "state_chip": STATE_CHIPS.get(self.state, ""),
            "editable": self._distri_plan_editable(),
            "started": self.state != "draft",
            "departed": _clock(self.departed_at),
            "saved": saved,
            "stop_count": len(stops),
            "parcel_count": sum(stops.mapped("parcels")),
        }

    def _distri_plan_place_row(self, place, idx):
        row = self._distri_ruta_place_payload(place)
        row.update({"key": place["key"], "idx": idx, "lat": place.get("lat"), "lng": place.get("lng"),
                    "doubtful": False, "town": ""})
        first = place["stops"][0]
        if not place["eton"]:
            row["town"] = first.partner_id._distri_town() or ""
            if "lat" in place:
                ship = (first.shipping_partner_id or first.partner_id).sudo()
                row["doubtful"] = ship._distri_location()["estado"] == "dudosa"
        return row

    def _distri_plan_view(self, order=None, recalc=False):
        """Everything /rutas/recorrido/<id> draws. `order`: stop ids in the
        order the admin is trying (not saved), `recalc`: OSRM's order again.
        Never writes."""
        self._distri_plan_check()
        params = self._distri_ruta_params()
        stops = self.sudo().stop_ids.sorted(lambda s: (s.sequence, s.id))
        places, missing = self._distri_ruta_places(stops, params["eton"])
        started = self.state != "draft"
        if started:
            order, recalc = None, False
        n = len(places)
        rows = [self._distri_plan_place_row(p, i) for i, p in enumerate(places, 1)]
        result = {
            "ok": True,
            "route": self._distri_plan_header(),
            "depot": list(params["depot"]),
            "places": [],
            "missing": [self._distri_ruta_place_payload(p) for p in missing],
            "osrm": True, "notice": "", "line": None, "matrix": None,
            "km": None, "km_text": "", "drive_min": None, "total_min": None, "total_text": "",
            "service_min": int(round(params["service_s"] / 60)),
            "source": "sistema", "dirty": False, "real": None,
        }
        durations = distances = None
        if n:
            points = [params["depot"]] + [(p["lat"], p["lng"]) for p in places] + [params["depot"]]
            try:
                durations, distances = rs.osrm_table(params["url"], points, params["timeout"])
                durations = _clean(durations, UNREACHABLE_S)
                distances = _clean(distances, 0.0)
            except OsrmError:
                result.update({"osrm": False, "notice": OSRM_DOWN})
        start_min = self._distri_plan_start_min()
        windows = [[]] + [p["hours"] for p in places] + [[]]
        positions = self._distri_plan_positions(places)
        saved = any(p is not None for p in positions)
        node = {sid: i for i, p in enumerate(places, 1) for sid in (s.id for s in p["stops"])}
        if order:
            seq = []
            for value in order:
                try:
                    i = node.get(int(value))
                except (TypeError, ValueError):
                    continue
                if i and i not in seq:
                    seq.append(i)
            asked = {i: k for k, i in enumerate(seq, 1)}
            pos = [asked.get(i) for i in range(1, n + 1)]
            seq = plan_order(pos, durations) if durations else \
                seq + [i for i in range(1, n + 1) if i not in asked]
            result.update({"source": "editado", "dirty": True})
        elif saved and not recalc:
            seq = plan_order(positions, durations) if durations else \
                [i for _p, i in sorted((p if p is not None else 10 ** 6, i)
                                       for i, p in enumerate(positions, 1))]
            result["source"] = "guardado"
        elif durations:
            seq = solve(durations, windows, start_min, params["service_s"], params["penalty_s"])
            result.update({"source": "sistema", "dirty": bool(recalc and saved)})
        else:
            seq = list(range(1, n + 1))
        # the rows in order, with the time into the tour
        t, cur, meters = 0.0, 0, 0.0
        for k, i in enumerate(seq, 1):
            row = dict(rows[i - 1], n=k, eta="", eta_offset="", closed=False)
            if durations:
                t += durations[cur][i]
                meters += distances[cur][i]
                clock = start_min + t / 60.0
                row["eta_offset"] = duration_text(t / 60.0)
                row["eta"] = hhmm(clock)
                row["closed"] = bool(places[i - 1]["hours"]) and not is_open(places[i - 1]["hours"], clock)
                t += params["service_s"]
                cur = i
            result["places"].append(row)
        if durations and seq:
            meters += distances[cur][n + 1]
            t += durations[cur][n + 1]
            _obj, drive, _closed = evaluate(seq, durations, windows, start_min, params["service_s"],
                                            params["penalty_s"], n + 1)
            result.update({
                "km": round(meters / 1000.0, 1), "km_text": km_text(meters),
                "drive_min": int(round(drive / 60.0)), "total_min": int(round(t / 60.0)),
                "total_text": duration_text(t / 60.0),
                # the client recomputes km and minutes while dragging
                "matrix": {"durations": [[round(v) for v in r] for r in durations],
                           "distances": [[round(v) for v in r] for r in distances]},
            })
            try:
                line, _m, _s = rs.osrm_route(params["url"], [params["depot"]] + [
                    (places[i - 1]["lat"], places[i - 1]["lng"]) for i in seq] + [params["depot"]],
                    params["timeout"])
                result["line"] = [list(p) for p in line]
            except OsrmError:
                result["notice"] = LINE_DOWN
        if started:
            result["real"] = self._distri_plan_real(places, missing, seq, result, params)
        return result

    # ------------------------------------------------------------ plan vs real

    def _distri_plan_visit_times(self):
        """stop id -> the first moment the driver was there: his «Llegué»
        (GPS «arrive»), else the visit close, else the visit on the phone."""
        times = {}
        marks = self.env["distri.route.gps"].sudo().search(
            [("route_id", "=", self.id), ("stop_id", "!=", False),
             ("kind", "in", ("arrive", "close_visit"))], order="device_time, id")
        for mark in marks:
            moment = mark.device_time or mark.received_at
            sid = mark.stop_id.id
            if moment and (sid not in times or moment < times[sid]):
                times[sid] = moment
        for stop in self.sudo().stop_ids:
            if stop.id not in times and stop.state != "pending" and stop.visit_captured_at:
                times[stop.id] = stop.visit_captured_at
        return times

    def _distri_plan_track(self):
        marks = self.env["distri.route.gps"].sudo().search(
            [("route_id", "=", self.id), ("missing", "=", False), ("purged", "=", False)],
            order="device_time, id")
        track = []
        for mark in marks:
            if mark.accuracy and mark.accuracy > GPS_MAX_ACCURACY_M:
                continue
            if not has_point(mark.latitude, mark.longitude):
                continue
            point = (round(mark.latitude, 6), round(mark.longitude, 6))
            if not track or track[-1] != point:
                track.append(point)
        if len(track) > TRACK_MAX:
            step = len(track) / float(TRACK_MAX)
            track = [track[int(k * step)] for k in range(TRACK_MAX - 1)] + [track[-1]]
        return track

    def _distri_plan_real(self, places, missing_places, seq, plan, params):
        times = self._distri_plan_visit_times()
        rank = {i: k for k, i in enumerate(seq, 1)}
        visits = []
        for i, place in enumerate(places, 1):
            moments = [times[s.id] for s in place["stops"] if s.id in times]
            if moments:
                visits.append({"i": i, "place": place, "at": min(moments)})
        for place in missing_places:
            moments = [times[s.id] for s in place["stops"] if s.id in times]
            if moments:
                visits.append({"i": None, "place": place, "at": min(moments)})
        visits.sort(key=lambda v: (v["at"], v["i"] or 0))
        ranked = [k for k, v in enumerate(visits) if v["i"]]
        kept = longest_kept([rank[visits[k]["i"]] for k in ranked])
        out_keys = {ranked[k] for k in range(len(ranked)) if k not in kept}
        plan_rows = {row["idx"]: row for row in plan["places"]}
        states = dict(self.env["distri.route.stop"]._fields["state"].selection)
        rows = []
        for k, visit in enumerate(visits):
            i = visit["i"]
            stops = visit["place"]["stops"]
            row = {
                "n": k + 1,
                "plan_n": rank.get(i) if i else None,
                "idx": i,
                "name": self._distri_ruta_place_payload(visit["place"])["name"],
                "at": _clock(visit["at"]),
                "plan_at": plan_rows[i]["eta"] if i in plan_rows else "",
                "out": k in out_keys,
                "missing": i is None,
                "state": ", ".join(dict.fromkeys(states.get(s.state, "") for s in stops)),
            }
            rows.append(row)
        visited = {v["i"] for v in visits if v["i"]}
        pending = [dict(n=rank[i], name=plan_rows[i]["name"], idx=i) for i in seq if i not in visited]
        # real time: departure to close (or now, while on the road)
        start = self.departed_at
        end = self.closed_at
        if not end and self.state != "on_route":
            last = self.env["distri.route.gps"].sudo().search(
                [("route_id", "=", self.id), ("kind", "=", "end")], order="device_time desc", limit=1)
            end = last.device_time
        running = not end
        elapsed = None
        if start:
            elapsed = ((end or fields.Datetime.now()) - start).total_seconds() / 60.0
        # real km: by street through the GPS marks (else through the visits)
        track = self._distri_plan_track()
        real_line, real_km = None, None
        path = track
        if len(path) < 2:
            path = [params["depot"]] + [(v["place"]["lat"], v["place"]["lng"])
                                        for v in visits if v["i"]]
            if not running:
                path.append(params["depot"])
        if len(path) >= 2 and plan["osrm"]:
            try:
                line, meters, _sec = rs.osrm_route(params["url"], path, params["timeout"])
                real_line, real_km = [list(p) for p in line], meters
            except OsrmError:
                real_line = None
        if real_line is None and len(track) >= 2:
            real_line = [list(p) for p in track]
        return {
            "visits": rows,
            "pending": pending,
            "out_count": len(out_keys),
            "running": running,
            "started_at": _clock(start),
            "ended_at": _clock(end),
            "elapsed_min": int(round(elapsed)) if elapsed is not None else None,
            "elapsed_text": duration_text(elapsed) if elapsed is not None else "",
            "km": round(real_km / 1000.0, 1) if real_km is not None else None,
            "km_text": km_text(real_km) if real_km is not None else "",
            "line": real_line,
            "track_points": len(track),
        }

    # ------------------------------------------------------------ save

    def _distri_plan_save(self, stop_ids):
        """«Guardar orden»: stop ids in the visit order (a place's stops
        together). Stops not in the list keep their place after the others."""
        self._distri_plan_check()
        if not self._distri_plan_editable():
            raise UserError(LEFT)
        stops = self.sudo().stop_ids
        by_id = {s.id: s for s in stops}
        ordered = []
        for value in stop_ids or []:
            try:
                stop = by_id.get(int(value))
            except (TypeError, ValueError):
                continue
            if stop and stop not in ordered:
                ordered.append(stop)
        if not ordered:
            raise UserError("Falta el orden.")
        ordered += [s for s in stops.sorted(lambda s: (s.sequence, s.id)) if s not in ordered]
        for pos, stop in enumerate(ordered, 1):
            if stop.plan_position != pos:
                stop.plan_position = pos
        self.sudo().write({"plan_saved_at": fields.Datetime.now(), "plan_saved_by_id": self.env.uid})
        names = []
        for stop in ordered:
            name = "Terminal ETON" if stop.is_parcel else stop.partner_id._distri_app_name()
            if not names or names[-1] != name:
                names.append(name)
        body = "Orden de visita sugerido guardado (lo ve el repartidor en «Ruta sugerida»): %s." % (
            " · ".join("%s. %s" % (k, name) for k, name in enumerate(names, 1)))
        self.sudo().message_post(body=body, author_id=self.env.user.partner_id.id)
        return True

    def _distri_plan_clear(self):
        """«Volver al cálculo automático»: the driver gets the solver's order."""
        self._distri_plan_check()
        if not self._distri_plan_editable():
            raise UserError(LEFT)
        stops = self.sudo().stop_ids.filtered("plan_position")
        if not stops and not self.plan_saved_at:
            return False
        stops.write({"plan_position": 0})
        self.sudo().write({"plan_saved_at": False, "plan_saved_by_id": False})
        self.sudo().message_post(
            body="Se quitó el orden de visita guardado: el repartidor vuelve a ver el cálculo automático.",
            author_id=self.env.user.partner_id.id)
        return True

