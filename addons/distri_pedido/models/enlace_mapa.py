"""19.0.1.129.123 («Enlace de Google Maps»): the point of a pasted link.

The office pastes, on the customer's contact form, the Google Maps link of
the shop (or the coordinates as text) and the location is taken from it
when the form is saved (controllers/contactos.py). This module only reads
the link; it writes nothing.

`leer_enlace(text)` returns `(lat, lng, kind)`:

- `kind` is "pin" (an exact point: a dropped pin, coordinates, a place's
  own point) or "direccion" (Google found the place by its address text:
  /maps/place/<address>/… or /maps/search/<address>/…), which the
  customer card flags as worth checking.
- Full google.<tld>/maps URLs, in this order of preference: `!3d<lat>!4d<lng>`
  (the place's exact point); `/maps/search/<lat>,<lng>` or
  `/maps/place/<lat>,<lng>`; the `q` / `query` / `ll` / `destination` /
  `daddr` parameters with `lat,lng`; LAST the `@lat,lng,zoom` of the map
  view (only the centre of the screen).
- Short links (maps.app.goo.gl/…, goo.gl/maps/…) are opened without
  following redirects, reading `Location`, at most MAX_HOPS hops of
  TIMEOUT seconds each, and only over https towards Google's own hosts
  (no other host is ever requested: SSRF guard).
- Plain coordinates: «-39.0040929, -67.5724679» (or a dropped pin's
  «39°00'14.7"S 67°34'20.9"W»).

A point outside the delivery area (ZONA) is refused. Every refusal is an
`EnlaceError` whose message is the one the form shows.
"""
import re
from urllib.parse import parse_qs, unquote, unquote_plus, urljoin, urlsplit

import requests

TIMEOUT = 5
MAX_HOPS = 3
MAX_LENGTH = 2000
# the business's delivery area, generously (lat, lng)
ZONA = ((-42.0, -36.0), (-72.0, -63.0))

ERROR_ILEGIBLE = "No se pudo leer la ubicación del enlace."
ERROR_FUERA = "El enlace apunta fuera de la zona de reparto."
ERROR_RED = "No se pudo abrir el enlace corto; pegue el enlace completo de Google Maps."

KIND_PIN = "pin"
KIND_DIRECCION = "direccion"

SHORT_HOSTS = ("maps.app.goo.gl", "goo.gl")
QUERY_KEYS = ("q", "query", "ll", "destination", "daddr")

_NUM = r"[-+]?\d{1,3}(?:\.\d+)?"
_PAIR_RE = re.compile(r"^\s*(%s)\s*[,;\s]\s*(%s)\s*$" % (_NUM, _NUM))
_DATA_RE = re.compile(r"!3d(%s)!4d(%s)" % (_NUM, _NUM))
_PATH_RE = re.compile(r"/maps/(search|place)/([^/]+)")
_AT_RE = re.compile(r"/@(%s),(%s)(?:,|$|/)" % (_NUM, _NUM))
_URL_RE = re.compile(r"(?:^|(?<=\s))(?:https?://)?(?:[\w-]+\.)*(?:google\.[a-z.]{2,6}|goo\.gl)/\S+",
                     re.IGNORECASE)
# a dropped pin's name: 39°00'14.7"S 67°34'20.9"W
_DMS_RE = re.compile(r"^\s*(\d{1,3})°\s*(\d{1,2})'\s*([\d.]+)\"\s*([NS])[\s,]*"
                     r"(\d{1,3})°\s*(\d{1,2})'\s*([\d.]+)\"\s*([EW])\s*$", re.IGNORECASE)
# google.com, google.com.ar, google.ar, google.co.uk … with any subdomain
_GOOGLE_RE = re.compile(r"^(?:[a-z0-9-]+\.)*google\.(?:com|[a-z]{2}|com\.[a-z]{2}|co\.[a-z]{2})$")


class EnlaceError(ValueError):
    """The link gives no usable point; `args[0]` is the form's message."""


def _pair(text):
    """(lat, lng) from «lat,lng» text, or None."""
    match = _PAIR_RE.match(text or "")
    if not match:
        return None
    return float(match.group(1)), float(match.group(2))


def _dms(text):
    """(lat, lng) from «39°00'14.7"S 67°34'20.9"W», or None."""
    match = _DMS_RE.match(text or "")
    if not match:
        return None
    g = match.groups()
    try:
        lat = int(g[0]) + int(g[1]) / 60 + float(g[2]) / 3600
        lng = int(g[4]) + int(g[5]) / 60 + float(g[6]) / 3600
    except ValueError:
        return None
    return (-lat if g[3].upper() == "S" else lat), (-lng if g[7].upper() == "W" else lng)


def is_google_host(host):
    return bool(_GOOGLE_RE.match((host or "").lower()))


def is_short_link(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host == "maps.app.goo.gl":
        return True
    return host == "goo.gl" and parts.path.startswith("/maps")


def parse_maps_url(url):
    """(lat, lng, kind) of a full Google Maps URL; None when it has no point."""
    parts = urlsplit(url)
    if not is_google_host(parts.hostname):
        return None
    full = unquote(url)
    path = unquote(parts.path)
    kind = KIND_PIN
    place = _PATH_RE.search(parts.path)
    place_point = None
    if place:
        segment = unquote_plus(place.group(2))
        place_point = _pair(segment) or _dms(segment)
        if place_point is None and segment.strip():
            kind = KIND_DIRECCION
    data = _DATA_RE.findall(full)
    if data:
        lat, lng = data[-1]
        return float(lat), float(lng), kind
    if place_point:
        return place_point[0], place_point[1], KIND_PIN
    query = parse_qs(parts.query)
    for key in QUERY_KEYS:
        for value in query.get(key, ()):
            point = _pair(value)
            if point:
                return point[0], point[1], kind
    at = _AT_RE.search(path)
    if at:
        return float(at.group(1)), float(at.group(2)), kind
    return None


def _http_head(url):
    """One request, never following a redirect (the caller checks each hop)."""
    return requests.head(url, allow_redirects=False, timeout=TIMEOUT)


def resolve_short_link(url):
    """The full Google Maps URL a short link points to. Only https, only
    Google's hosts, at most MAX_HOPS hops."""
    current = url
    for _hop in range(MAX_HOPS):
        parts = urlsplit(current)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or host not in SHORT_HOSTS:
            raise EnlaceError(ERROR_ILEGIBLE)
        try:
            response = _http_head(current)
        except requests.RequestException:
            raise EnlaceError(ERROR_RED) from None
        location = response.headers.get("Location") if 300 <= response.status_code < 400 else None
        if not location:
            raise EnlaceError(ERROR_RED)
        current = urljoin(current, location)
        parts = urlsplit(current)
        host = (parts.hostname or "").lower()
        if host.startswith("consent.") and is_google_host(host):
            # Google's cookie page: the real target is its `continue`
            target = parse_qs(parts.query).get("continue", [""])[0]
            if target:
                current = target
                parts = urlsplit(current)
                host = (parts.hostname or "").lower()
        if is_google_host(host):
            if parts.scheme != "https":
                raise EnlaceError(ERROR_ILEGIBLE)
            return current
        if host not in SHORT_HOSTS:
            raise EnlaceError(ERROR_ILEGIBLE)
    raise EnlaceError(ERROR_ILEGIBLE)


def _in_zone(lat, lng):
    (lat_lo, lat_hi), (lng_lo, lng_hi) = ZONA
    return lat_lo <= lat <= lat_hi and lng_lo <= lng <= lng_hi


def link_url(text):
    """The URL inside the pasted text (a share often comes with the shop's
    name before it), with https:// when the scheme is missing; "" when the
    text is no Google link."""
    match = _URL_RE.search(text or "")
    if not match:
        return ""
    url = match.group(0).rstrip(".,;)")
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    return url


def leer_enlace(text):
    """(lat, lng, kind) of a pasted Google Maps link or «lat, lng» text,
    rounded to 7 decimals. EnlaceError otherwise."""
    text = (text or "").strip()[:MAX_LENGTH]
    if not text:
        raise EnlaceError(ERROR_ILEGIBLE)
    point = _pair(text) or _dms(text)
    kind = KIND_PIN
    if point is None:
        url = link_url(text)
        if not url:
            raise EnlaceError(ERROR_ILEGIBLE)
        if is_short_link(url):
            url = resolve_short_link(url)
        parsed = parse_maps_url(url)
        if not parsed:
            raise EnlaceError(ERROR_ILEGIBLE)
        point, kind = parsed[:2], parsed[2]
    lat, lng = round(point[0], 7), round(point[1], 7)
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
        raise EnlaceError(ERROR_ILEGIBLE)
    if not _in_zone(lat, lng):
        raise EnlaceError(ERROR_FUERA)
    return lat, lng, kind
