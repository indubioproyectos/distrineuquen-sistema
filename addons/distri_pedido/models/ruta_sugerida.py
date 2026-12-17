"""19.0.1.129.114 («Ruta sugerida», phase 1): a suggested visit order for the
driver, by street, that he may copy into his list or ignore.

Owner decisions (13/12/2026, propuesta-rutas-2026-12-13 «Recorrido»):

- The driver's main screen stays his reorderable list (app5.js). The button
  «Ruta sugerida» opens another screen (static/src/reparto/app6.js) with the
  km and minutes, the suggested order, «Usar este orden» (through app5.js's
  own reorder and sync, with «Deshacer») and «Volver a mi lista». Never
  imposed.
- «Cargar en este orden»: the same route reversed, an optional help for when
  he asks for his orders at the depot (if he loads that way, the 129.113
  reverse-load rule leaves his list in the suggested order at departure).
- The tour starts and ends at the depot. Mid-route it starts from his last
  known position: the newest GPS point of the route (taken at one of the
  four moments of models/reparto_gps.py, never asked for here) if it is
  recent, else the last visited stop.
- Parcels go to the ETON terminal; all of a route's parcels are ONE stop
  there. Stops without a usable point are listed at the end, «sin
  ubicación». Only pending stops count.
- The siesta is a PREFERENCE: arriving while the customer is closed
  (res.partner.distri_delivery_hours) costs a penalty equivalent to ~15 min
  of driving. Service time per stop: 9 min.
- Driving times and km come from the company's own OSRM server
  (distri_pedido.osrm_url, default http://osrm:5000; /srv/osrm/LEEME.md),
  a duration/distance matrix. Customer points never leave the server. With
  OSRM down or slow (3 s timeout) the answer says so and nothing else
  changes.

The solver (`solve`) is the one of osrm/osrm_recorrido.py: nearest neighbour,
then 2-opt and or-opt with the full time evaluation (arrival clock, closed
penalty), on the asymmetric OSRM duration matrix, under a time budget.
"""
import http.client
import json
import math
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from odoo import fields, models
from odoo.exceptions import UserError

from .reparto_cliente import AR_TZ
from .ubicacion import has_point

PARAM_OSRM_URL = "distri_pedido.osrm_url"
PARAM_DEPOT = "distri_pedido.ruta_deposito"
PARAM_ETON = "distri_pedido.ruta_terminal_eton"
PARAM_SERVICE = "distri_pedido.ruta_servicio_min"
PARAM_PENALTY = "distri_pedido.ruta_siesta_penalidad_min"
PARAM_TIMEOUT = "distri_pedido.osrm_timeout_s"

DEFAULT_OSRM_URL = "http://osrm:5000"
# the depot (propuesta-rutas-2026-12-13/scripts/comun.py); the company's own
# point wins when it has one
DEFAULT_DEPOT = (-38.9527702, -68.1199905)
DEFAULT_ETON = (-38.957813059565076, -68.10556981757429)
DEFAULT_SERVICE_MIN = 9
DEFAULT_PENALTY_MIN = 15
DEFAULT_TIMEOUT_S = 3.0
# the last GPS point of the route counts as «where he is» this long
GPS_FRESH_MIN = 60
GPS_MAX_ACCURACY_M = 200
# solver budget, seconds (routes have up to ~35 stops)
SOLVE_BUDGET_S = 0.6
# a pair OSRM cannot route (null in the matrix): very expensive, never chosen
UNREACHABLE_S = 6 * 3600
# Google Maps directions: the next stops as waypoints (destination included)
MAPS_STOPS = 4

ERROR_OSRM = ("No se pudo calcular la ruta sugerida ahora (el servidor de mapas no responde). "
              "Tu lista sigue igual; probá de nuevo en un rato.")


class OsrmError(Exception):
    pass


# ------------------------------------------------------------------ pure part

def parse_hours(text):
    """'10:00-15:00;18:00-23:00' -> [(600, 900), (1080, 1380)], minutes of the
    day. Unreadable parts are skipped; an empty answer means «no restriction»."""
    out = []
    for part in (text or "").split(";"):
        if "-" not in part:
            continue
        start, end = part.split("-")[:2]
        try:
            hs, ms = start.strip().split(":")[:2]
            he, me = end.strip().split(":")[:2]
            a, b = int(hs) * 60 + int(ms), int(he) * 60 + int(me)
        except ValueError:
            continue
        if 0 <= a < b <= 24 * 60:
            out.append((a, b))
    return out


def is_open(windows, minute):
    """Open at `minute` of the day (no windows: always)."""
    if not windows:
        return True
    minute = minute % (24 * 60)
    return any(a <= minute < b for a, b in windows)


def evaluate(order, durations, windows, start_min, service_s, penalty_s, end):
    """(objective, driving seconds, closed arrivals) of visiting the nodes of
    `order` from node 0 and ending at node `end`."""
    t = start_min * 60.0
    cur, drive, closed = 0, 0.0, 0
    for i in order:
        d = durations[cur][i]
        drive += d
        t += d
        if windows[i] and not is_open(windows[i], t / 60.0):
            closed += 1
        t += service_s
        cur = i
    drive += durations[cur][end]
    return drive + penalty_s * closed, drive, closed


def solve(durations, windows, start_min, service_s, penalty_s, budget_s=SOLVE_BUDGET_S):
    """Nodes: 0 = start, 1..n = stops, n + 1 = end (the depot). Returns the
    visit order of 1..n. Deterministic: ties go to the lower index."""
    n = len(durations) - 2
    end = n + 1
    if n <= 0:
        return []
    deadline = time.monotonic() + budget_s

    def obj(o):
        return evaluate(o, durations, windows, start_min, service_s, penalty_s, end)[0]

    left, order, cur = set(range(1, n + 1)), [], 0
    while left:
        j = min(left, key=lambda i: (durations[cur][i], i))
        order.append(j)
        left.remove(j)
        cur = j
    best = obj(order)
    improved = True
    while improved and time.monotonic() < deadline:
        improved = False
        # 2-opt: reverse a segment
        for i in range(n - 1):
            for k in range(i + 1, n):
                o = order[:i] + order[i:k + 1][::-1] + order[k + 1:]
                c = obj(o)
                if c < best - 1e-6:
                    order, best, improved = o, c, True
            if time.monotonic() >= deadline:
                break
        # or-opt: move a segment of 1 to 3 stops elsewhere
        for length in (1, 2, 3):
            for i in range(n - length + 1):
                seg, rest = order[i:i + length], order[:i] + order[i + length:]
                for j in range(len(rest) + 1):
                    if j == i:
                        continue
                    o = rest[:j] + seg + rest[j:]
                    c = obj(o)
                    if c < best - 1e-6:
                        order, best, improved = o, c, True
                        break
                if improved or time.monotonic() >= deadline:
                    break
            if improved or time.monotonic() >= deadline:
                break
    return order


def _coords(points):
    return ";".join("%.6f,%.6f" % (lng, lat) for lat, lng in points)


def _osrm_get(url, timeout):
    """One OSRM answer (a dict with code "Ok"), or OsrmError."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as res:
            data = json.loads(res.read().decode("utf-8"))
    # http.client.HTTPException: IncompleteRead and the like when OSRM
    # restarts in the middle of an answer (19.0.1.129.116)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as exc:
        raise OsrmError(str(exc)) from exc
    if not isinstance(data, dict) or data.get("code") != "Ok":
        raise OsrmError("OSRM: %s" % (data.get("code") if isinstance(data, dict) else "?"))
    return data


def osrm_route(base_url, points, timeout):
    """«Ruta sugerida» phase 2: OSRM /route through `points` [(lat, lng)] in
    that order: (line [(lat, lng)...] by street, meters, seconds). Raises
    OsrmError on any failure."""
    url = "%s/route/v1/driving/%s?overview=full&geometries=geojson&steps=false" % (
        base_url.rstrip("/"), _coords(points))
    data = _osrm_get(url, timeout)
    try:
        best = data["routes"][0]
        line = [(round(float(lat), 6), round(float(lng), 6))
                for lng, lat in best["geometry"]["coordinates"]]
        return line, float(best["distance"]), float(best["duration"])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise OsrmError("OSRM: ruta incompleta") from exc


def plan_order(positions, durations):
    """«Ruta sugerida» phase 2: the visit order (nodes 1..n, as `solve`) of a
    plan saved by administración. positions[i - 1] is the saved position of
    node i, or None for a stop added after the plan was saved: those go,
    one by one, where they add the least driving (cheapest insertion)."""
    n = len(positions)
    end = n + 1
    order = [i for _p, i in sorted((p, i) for i, p in enumerate(positions, 1) if p is not None)]
    for i in (i for i, p in enumerate(positions, 1) if p is None):
        path = [0] + order + [end]
        best_at, best_cost = 0, None
        for k in range(len(path) - 1):
            a, b = path[k], path[k + 1]
            cost = durations[a][i] + durations[i][b] - durations[a][b]
            if best_cost is None or cost < best_cost - 1e-6:
                best_at, best_cost = k, cost
        order.insert(best_at, i)
    return order


def osrm_table(base_url, points, timeout):
    """OSRM /table: (durations s, distances m) between `points` [(lat, lng)].
    Raises OsrmError on any failure (down, slow, unexpected answer)."""
    url = "%s/table/v1/driving/%s?annotations=duration,distance" % (
        base_url.rstrip("/"), _coords(points))
    data = _osrm_get(url, timeout)
    durations, distances = data.get("durations"), data.get("distances")
    size = len(points)
    if not (isinstance(durations, list) and isinstance(distances, list)
            and len(durations) == size and len(distances) == size):
        raise OsrmError("OSRM: matriz incompleta")
    return durations, distances


def _clean(matrix, fill):
    return [[fill if v is None else float(v) for v in row] for row in matrix]


def hhmm(minute):
    minute = int(round(minute)) % (24 * 60)
    return "%d:%02d" % (minute // 60, minute % 60)


def duration_text(minutes):
    minutes = int(round(minutes))
    if minutes < 60:
        return "%d min" % minutes
    return "%d h %02d min" % (minutes // 60, minutes % 60)


def opens_text(windows, minute):
    """«abre 18:00» for a closed arrival (the next opening that day)."""
    later = [a for a, _b in windows if a > minute % (24 * 60)]
    return "abre %s" % hhmm(min(later)) if later else "ya cerró"


def maps_directions_url(points):
    """Google Maps directions from where the phone is, through the next stops."""
    if not points:
        return ""
    pts = ["%.6f,%.6f" % p for p in points[:MAPS_STOPS]]
    url = "https://www.google.com/maps/dir/?api=1&travelmode=driving&destination=%s" % pts[-1]
    if len(pts) > 1:
        url += "&waypoints=%s" % quote("|".join(pts[:-1]), safe=",")
    return url


def _point_param(value, default):
    try:
        lat, lng = (float(x) for x in str(value or "").split(",")[:2])
    except ValueError:
        return default
    return (lat, lng) if has_point(lat, lng) else default


# ------------------------------------------------------------------ Odoo part

class DistriRouteSugerida(models.Model):
    _inherit = "distri.route"

    def _distri_ruta_params(self):
        get = self.env["ir.config_parameter"].sudo().get_param

        def number(key, default, low, high):
            try:
                value = float(get(key) or default)
            except ValueError:
                value = default
            return min(max(value, low), high)

        company_point = self.company_id.partner_id.sudo()
        depot = None
        if has_point(company_point.partner_latitude, company_point.partner_longitude):
            depot = (company_point.partner_latitude, company_point.partner_longitude)
        return {
            "url": (get(PARAM_OSRM_URL) or DEFAULT_OSRM_URL).strip(),
            "depot": depot or _point_param(get(PARAM_DEPOT), DEFAULT_DEPOT),
            "eton": _point_param(get(PARAM_ETON), DEFAULT_ETON),
            "service_s": number(PARAM_SERVICE, DEFAULT_SERVICE_MIN, 0, 60) * 60,
            "penalty_s": number(PARAM_PENALTY, DEFAULT_PENALTY_MIN, 0, 240) * 60,
            "timeout": number(PARAM_TIMEOUT, DEFAULT_TIMEOUT_S, 0.5, 10),
        }

    def _distri_ruta_now(self):
        """Minutes of the day in Argentina (the arrival clock)."""
        now = datetime.now(timezone.utc).astimezone(AR_TZ)
        return now.hour * 60 + now.minute + now.second / 60.0

    def _distri_ruta_places(self, stops, eton):
        """The stops grouped into places: (places with a point, places without).
        A place: key, lat, lng, eton, stops (the route stops, in their order),
        hours (windows), hours_text."""
        places, by_key, missing = [], {}, []
        for stop in stops:
            ship = (stop.shipping_partner_id or stop.partner_id).sudo()
            if stop.is_parcel:
                key, lat, lng, eton_stop = "eton", eton[0], eton[1], True
            else:
                loc = ship._distri_location()
                if not loc["has_point"]:
                    key = "sin:%s" % ship.id
                    place = by_key.get(key)
                    if not place:
                        place = by_key[key] = {"key": key, "stops": [], "eton": False, "hours": [],
                                               "hours_text": ""}
                        missing.append(place)
                    place["stops"].append(stop)
                    continue
                lat, lng, eton_stop = loc["lat"], loc["lng"], False
                key = "%.5f,%.5f" % (lat, lng)
            place = by_key.get(key)
            if not place:
                place = by_key[key] = {"key": key, "lat": lat, "lng": lng, "eton": eton_stop,
                                       "stops": [], "hours": [], "hours_text": ""}
                places.append(place)
            place["stops"].append(stop)
            if not eton_stop and not place["hours"] and ship.distri_delivery_hours:
                place["hours"] = parse_hours(ship.distri_delivery_hours)
                place["hours_text"] = ship.distri_delivery_hours if place["hours"] else ""
        return places, missing

    def _distri_ruta_origin(self, done, last_done_id, depot, eton):
        """(point, label) where the tour starts. Before any visit: the depot.
        Mid-route: the newest recent GPS point of the route, else the last
        visited stop."""
        if not done:
            return depot, "Sale del depósito"
        since = fields.Datetime.now() - timedelta(minutes=GPS_FRESH_MIN)
        gps = self.env["distri.route.gps"].sudo().search([
            ("route_id", "=", self.id), ("kind", "in", ("start", "arrive", "close_visit")),
            ("missing", "=", False), ("purged", "=", False),
            ("received_at", ">=", since),
        ], order="device_time desc, id desc", limit=5)
        for point in gps:
            ok_accuracy = not point.accuracy or point.accuracy <= GPS_MAX_ACCURACY_M
            if ok_accuracy and has_point(point.latitude, point.longitude):
                return (point.latitude, point.longitude), "Desde tu última ubicación"
        last = done.filtered(lambda s: s.id == last_done_id)[:1]
        if not last:
            last = done.sorted(lambda s: (s.visit_captured_at or datetime.min, s.id))[-1:]
        if last.is_parcel:
            return eton, "Desde la terminal (última visita)"
        loc = (last.shipping_partner_id or last.partner_id).sudo()._distri_location()
        if loc["has_point"]:
            return (loc["lat"], loc["lng"]), "Desde %s (última visita)" % last.partner_id._distri_app_name()
        return depot, "Desde el depósito"

    def _distri_ruta_place_payload(self, place):
        stops = place["stops"]
        first = stops[0]
        ship = (first.shipping_partner_id or first.partner_id).sudo()
        if place["eton"]:
            name = "Terminal ETON · encomiendas"
            address = ", ".join(dict.fromkeys(
                s.order_id.sudo()._distri_parcel_town() or "" for s in stops if s.order_id)) or ""
        else:
            names = list(dict.fromkeys(s.partner_id._distri_app_name() for s in stops))
            name = " · ".join(names)
            address = ", ".join(p for p in (ship.street, ship.street2, first.partner_id._distri_town()) if p)
        return {
            "stop_ids": [s.id for s in stops],
            "name": name,
            "address": address,
            "eton": place["eton"],
            "orders": len(stops),
            "parcels": sum(s.order_id.sudo().distri_bultos or 0 for s in stops),
            "hours": place.get("hours_text") or "",
        }

    def _distri_suggested_route(self, pending_ids=None, last_done_id=None):
        """«Ruta sugerida» for the driver app. `pending_ids`: the stops still
        pending on the phone (its outbox may be ahead of the server); None
        trusts the server. Never writes anything."""
        self.ensure_one()
        if self.kind != "route" or self.state not in ("draft", "on_route"):
            raise UserError("Esta ruta ya no está en curso.")
        params = self._distri_ruta_params()
        all_stops = self.stop_ids.sorted(lambda s: (s.sequence, s.id))
        pending = all_stops.filtered(lambda s: s.state == "pending")
        if pending_ids is not None:
            wanted = set()
            for value in pending_ids:
                try:
                    wanted.add(int(value))
                except (TypeError, ValueError):
                    continue
            pending = pending.filtered(lambda s: s.id in wanted)
        done = all_stops - pending
        places, missing = self._distri_ruta_places(pending, params["eton"])
        start_min = self._distri_ruta_now()
        result = {"ok": True, "stops": [], "missing": [], "km": 0.0, "minutes": 0, "total_minutes": 0,
                  "closed": 0, "origin": "", "maps_url": "", "start": hhmm(start_min), "back": "",
                  "service_min": int(round(params["service_s"] / 60)), "planned": False,
                  "penalty_min": int(round(params["penalty_s"] / 60))}
        result["missing"] = [dict(self._distri_ruta_place_payload(p), missing=True) for p in missing]
        if places:
            origin, result["origin"] = self._distri_ruta_origin(
                done, last_done_id, params["depot"], params["eton"])
            points = [origin] + [(p["lat"], p["lng"]) for p in places] + [params["depot"]]
            try:
                durations, distances = osrm_table(params["url"], points, params["timeout"])
            except OsrmError:
                return {"ok": False, "error": ERROR_OSRM}
            durations = _clean(durations, UNREACHABLE_S)
            distances = _clean(distances, 0.0)
            windows = [[]] + [p["hours"] for p in places] + [[]]
            # «Ruta sugerida» phase 2: the order administración saved wins
            # (models/ruta_plan.py); without one, the solver's
            positions = self._distri_plan_positions(places)
            if any(p is not None for p in positions):
                order = plan_order(positions, durations)
                result["planned"] = True
            else:
                order = solve(durations, windows, start_min, params["service_s"], params["penalty_s"])
            end = len(places) + 1
            _obj, drive, closed = evaluate(order, durations, windows, start_min,
                                           params["service_s"], params["penalty_s"], end)
            t, cur, meters = start_min * 60.0, 0, 0.0
            for i in order:
                place = places[i - 1]
                t += durations[cur][i]
                meters += distances[cur][i]
                row = self._distri_ruta_place_payload(place)
                row["eta"] = hhmm(t / 60.0)
                row["closed"] = bool(place["hours"]) and not is_open(place["hours"], t / 60.0)
                row["closed_text"] = ("Llega con el local cerrado (%s)" % opens_text(place["hours"], t / 60.0)
                                      if row["closed"] else "")
                result["stops"].append(row)
                t += params["service_s"]
                cur = i
            meters += distances[cur][end]
            t += durations[cur][end]
            result.update({
                "km": round(meters / 1000.0, 1),
                "minutes": int(round(drive / 60.0)),
                "total_minutes": int(round(t / 60.0 - start_min)),
                "minutes_text": duration_text(drive / 60.0),
                "total_text": duration_text(t / 60.0 - start_min),
                "back": hhmm(t / 60.0),
                "closed": closed,
                "maps_url": maps_directions_url([(places[i - 1]["lat"], places[i - 1]["lng"]) for i in order]),
            })
        result["order"] = [sid for row in result["stops"] + result["missing"] for sid in row["stop_ids"]]
        return result
