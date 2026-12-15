"""19.0.1.129.115: the pre-assignment rule, pure Python (no Odoo).

The same rule as the approved proposal (propuesta-rutas-2026-12-13,
scripts/05_recalculo.py and pub/regla.js «recalcular»/«probar»), for ONE
recompute over a snapshot of the day:

- Two zone routes in Neuquén city, split by a straight line at a fixed angle
  (155°). A point's projection on the line's normal is
  ``x·cos(angle) + y·sin(angle)`` (km from the depot, x east, y north); an
  order goes to lane «a» (west and north, the depot side) when its projection
  is >= the line position t, else to lane «b» (centre and east).
- The line is tried every 0.25 km within ``base_t ± band`` and the one with
  the smallest load gap wins (ties: the one closest to the base).
  Load of a lane = w_stops·stops/stops_ref + w_parcels·bultos/ref_lane, with
  ref_lane the Fiorino's limit for the Fiorino lane and the Jumper's soft
  reference for the other. All the parcels (encomiendas) of a lane are ONE
  stop (the ETON terminal).
- The Fiorino's open trip never goes over its limit: when it would, the
  Fiorino's pending orders closest to the line go to the other lane.
- Hysteresis: the line only moves when the new one lowers the gap by at
  least ``delta``; a pending order within ``deadband`` km of the line keeps
  the lane it already had.

Items (dicts): id, proj (km; pending items only), bultos, parcel (bool),
lane ("a" / "b" / None) and kind:
  "pending"  the rule may place it (and move it later);
  "fixed"    on a lane's open trip, never moved (by hand, loaded, …): counts
             for the load and for the Fiorino's open trip;
  "gone"     on a trip that already left (or whose load was checked):
             counts for the day's load only.
The order of the pending items breaks ties (oldest packed first).
"""
import math

LANES = ("a", "b")

DEFAULT_PARAMS = {
    "angle": 155.0,
    "base_t": -1.0,
    "band": 3.0,
    "w_stops": 0.7,
    "w_parcels": 0.3,
    "stops_ref": 25.0,
    "fiorino_ref": 84.0,
    "jumper_ref": 120.0,
    "delta": 0.08,
    "deadband": 1.0,
}
STEP_KM = 0.25


def other(lane):
    return "b" if lane == "a" else "a"


def km_xy(lat, lng, depot):
    """(x east, y north) in km from the depot (the proposal's comun.xy)."""
    return ((lng - depot[1]) * 111.32 * math.cos(math.radians(depot[0])),
            (lat - depot[0]) * 110.57)


def projection(x, y, angle):
    a = math.radians(angle)
    return x * math.cos(a) + y * math.sin(a)


def _round4(value):
    """Math.round(v * 1e4) / 1e4, as regla.js."""
    return math.floor(value * 1e4 + 0.5) / 1e4


def refs_for(params, fiorino):
    return {lane: params["fiorino_ref"] if lane == fiorino else params["jumper_ref"]
            for lane in LANES}


def loads(items, assign):
    """{lane: [stops, bultos]}; the parcels of a lane are one stop."""
    out = {lane: [0, 0] for lane in LANES}
    eton = {lane: False for lane in LANES}
    for item in items:
        lane = assign.get(item["id"])
        if lane not in out:
            continue
        if item["parcel"]:
            if not eton[lane]:
                out[lane][0] += 1
                eton[lane] = True
        else:
            out[lane][0] += 1
        out[lane][1] += item["bultos"]
    return out


def lane_load(params, ref, stops, bultos):
    return params["w_stops"] * stops / params["stops_ref"] + params["w_parcels"] * bultos / ref


def gap(params, refs, items, assign):
    ld = loads(items, assign)
    return abs(lane_load(params, refs["a"], *ld["a"]) - lane_load(params, refs["b"], *ld["b"]))


def try_line(params, items, t, fiorino=None):
    """The assignment of every item with the line at t (regla.js «probar»)."""
    assign = {}
    pending = []
    for item in items:
        if item["kind"] == "pending":
            pending.append(item)
            if item["lane"] in LANES and abs(item["proj"] - t) < params["deadband"]:
                assign[item["id"]] = item["lane"]
            else:
                assign[item["id"]] = "a" if item["proj"] >= t else "b"
        elif item["lane"] in LANES:
            assign[item["id"]] = item["lane"]
    if fiorino in LANES:
        open_load = sum(i["bultos"] for i in items
                        if i["kind"] != "gone" and assign.get(i["id"]) == fiorino)
        if open_load > params["fiorino_ref"]:
            candidates = sorted((i for i in pending if assign[i["id"]] == fiorino),
                                key=lambda i: abs(i["proj"] - t))
            for item in candidates:
                if open_load <= params["fiorino_ref"]:
                    break
                assign[item["id"]] = other(fiorino)
                open_load -= item["bultos"]
    return assign


def recompute(params, items, line=None, fiorino=None):
    """(t, assignment) of one recompute (regla.js «recalcular»). `line`: the
    line kept from the previous recompute of the day, or None."""
    refs = refs_for(params, fiorino)
    steps = int(round(params["band"] / STEP_KM))
    best = None
    for i in range(-steps, steps + 1):
        t = params["base_t"] + i * STEP_KM
        assign = try_line(params, items, t, fiorino)
        key = (_round4(gap(params, refs, items, assign)), abs(i))
        if best is None or key < best[0]:
            best = (key, t, assign)
    t, assign = best[1], best[2]
    if line is not None and t != line:
        previous = try_line(params, items, line, fiorino)
        if gap(params, refs, items, previous) - gap(params, refs, items, assign) < params["delta"]:
            t, assign = line, previous
    return t, assign
