"""Landing of the practice environment and the passwordless role buttons.

Everything here requires the system parameter distri_practica.activo = '1'
(set only by the sanitize step of /srv/odoo-lab/practica, i.e. only in the
practice database). Without it «/» is the normal public site and the role
buttons refuse.

A role button POSTs /practica/entrar with the role and the company's short
access code (distri_practica.codigo). The server checks the code once per
browser session, then opens a session as the FIXED practice user of that
role (data/usuarios.xml) and redirects to the role's main screen. Nothing
the visitor sends chooses the user: only the role key, looked up in ROLES.

«Hacer un pedido como cliente» (CUSTOMER_ROLES) is the customer side: the
same guarded POST opens a session as the practice PORTAL user (a contact of
one anonymized customer, chosen every night by sembrar.py) and lands on the
public order page /pedido. «Como visitante sin cuenta» (VISITOR_KEY) only
closes the current session and lands on /pedido as an anonymous visitor.

19.0.1.3.0 (with distri_pedido 19.0.1.129.42): «Ir a practicar» from
production can carry a short-lived signed pass (distri_pedido controllers/
practica_pase.py). GET /practica/pase checks it with the key of PASS_KEY_FILE
(outside the database, so the nightly sanitize step never blanks it), takes
each pass once, marks the session like a right code and keeps the pass's
roles: the landing then shows those roles first, highlighted, without the
code. No key file: the pass is ignored and the code is asked, as before.
The landing also puts the logged-in practice user's own role first.
"""
import hmac
import json
import logging
import os
import threading
import time

from markupsafe import Markup

from odoo import http
from odoo.http import request
from odoo.tools import config

from odoo.addons.distri_pedido.controllers.sitio import SitioPublico

_logger = logging.getLogger(__name__)

PARAM_ACTIVE = "distri_practica.activo"
PARAM_CODE = "distri_practica.codigo"
# '1': the staff screens look exactly like production (no orange banner,
# models/ir_http.py); the landing keeps it
PARAM_MIRROR = "distri_practica.espejo"
# per-order case of the practice routes, written every night by sembrar.py
PARAM_CASES = "distri_practica.casos"
# set on the landing's own responses: the banner stays there in mirror mode
LANDING_HEADER = "X-Distri-Practica"
SESSION_OK = "distri_practica_ok"
# 19.0.1.3.0: the roles of a production pass (shown first on the landing)
SESSION_ROLES = "distri_practica_roles"
# the shared key of the production pass: a file, never the database
# (practica/config/distri_practica_pase.key on the host; Odoo option
# distri_practica_pase_file overrides the path)
PASS_KEY_FILE = "/etc/odoo/distri_practica_pase.key"
# the passes already taken (nonce -> expiry), pruned on every write
PARAM_USED_PASSES = "distri_practica.pases_usados"

# key, button label, one-line hint, user xmlid, main screen
ROLES = [
    ("armador", "Armador", "Arma los pedidos con el celular",
     "distri_practica.user_armador", "/armado"),
    ("repartidor", "Repartidor", "Sale a repartir, entrega y cobra",
     "distri_practica.user_repartidor_1", "/reparto"),
    ("deposito", "Depósito y despacho", "Controla la carga de los viajes y entrega en el local",
     "distri_practica.user_deposito", "/despacho"),
    ("cajero", "Cajero", "Abre, recibe y cierra la caja del día",
     "distri_practica.user_cajero", "/caja"),
    ("administracion", "Administración", "Revisa y aprueba pedidos, cuentas y cobros",
     "distri_practica.user_administracion", "/tablero"),
    ("gerencia", "Gerencia", "Ve todo: tablero, cajas, rutas y cobros",
     "distri_practica.user_gerencia", "/tablero"),
    ("vendedor", "Vendedor", "Carga pedidos de sus clientes",
     "distri_practica.user_vendedor", "/pedido"),
]
# more drivers: small links under «Repartidor», so several people can practice
# (Repartidor 3 is out delivering with the «Reparto v2» cases, sembrar.py)
EXTRA_ROLES = [
    ("repartidor2", "Repartidor 2", "", "distri_practica.user_repartidor_2", "/reparto"),
    ("repartidor3", "Repartidor 3", "", "distri_practica.user_repartidor_3", "/reparto"),
]
# the customer side: a portal (share) user, never an internal one
CUSTOMER_ROLES = [
    ("cliente", "Hacer un pedido como cliente",
     "Entrás como un comercio con cuenta: pedís, ves tu pedido, cómo pagar y tu cuenta",
     "distri_practica.user_cliente", "/pedido"),
]
CUSTOMER_KEYS = {r[0] for r in CUSTOMER_ROLES}
# order as an anonymous visitor: no user at all, the session is closed
VISITOR_KEY = "visitante"
VISITOR_URL = "/pedido"
ROLE_BY_KEY = {r[0]: r for r in ROLES + EXTRA_ROLES + CUSTOMER_ROLES}

# wrong codes: at most this many per IP in the window (per worker process)
MAX_FAILS = 10
FAIL_WINDOW = 600
_fails = {}
_fails_lock = threading.Lock()


def is_active(env):
    return env["ir.config_parameter"].sudo().get_param(PARAM_ACTIVE) == "1"


def is_mirror(env):
    return env["ir.config_parameter"].sudo().get_param(PARAM_MIRROR) == "1"


def practice_users(env):
    # sudo: the landing runs as whoever is logged in, and a staff role (e.g. the
    # salesperson) may not read other users; without it the landing failed and
    # the visitor got the generic website home instead of the role buttons
    users = env["res.users"].sudo()
    for _key, _label, _hint, xmlid, _url in ROLES + EXTRA_ROLES + CUSTOMER_ROLES:
        users |= (env.ref(xmlid, raise_if_not_found=False) or env["res.users"]).sudo()
    return users


def staff_practice_users(env):
    return practice_users(env).filtered(lambda u: not u.share)


_key_cache = {"path": None, "mtime": None, "key": ""}


def pass_key():
    """The practice side of the shared pass key ('' when not configured)."""
    path = config.get("distri_practica_pase_file") or PASS_KEY_FILE
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return ""
    if _key_cache["path"] != path or _key_cache["mtime"] != mtime:
        try:
            with open(path, encoding="utf-8") as handle:
                key = handle.read().strip()
        except OSError:
            key = ""
        _key_cache.update(path=path, mtime=mtime, key=key)
    return _key_cache["key"]


def take_pass_once(env, nonce, expiry, now=None):
    """True the first time a pass's nonce is seen; it is then kept until it
    expires. One transaction-level lock: two tabs opening the same link at
    once cannot both take it."""
    env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (774201,))
    Param = env["ir.config_parameter"].sudo()
    try:
        used = json.loads(Param.get_param(PARAM_USED_PASSES) or "{}")
    except ValueError:
        used = {}
    now = int(now if now is not None else time.time())
    used = {k: v for k, v in used.items() if isinstance(v, int) and v >= now}
    if nonce in used:
        return False
    used[nonce] = int(expiry)
    Param.set_param(PARAM_USED_PASSES, json.dumps(used))
    return True


def landing_order(keys, mine):
    """The role keys with the user's own first (their order kept)."""
    first = [k for k in mine if k in keys]
    return first + [k for k in keys if k not in first]


def _client_ip():
    return request.httprequest.remote_addr or "?"


def _too_many_fails(ip):
    now = time.time()
    with _fails_lock:
        recent = [t for t in _fails.get(ip, []) if now - t < FAIL_WINDOW]
        _fails[ip] = recent
        return len(recent) >= MAX_FAILS


def _add_fail(ip):
    with _fails_lock:
        _fails.setdefault(ip, []).append(time.time())


class PracticaLanding(SitioPublico):

    @http.route()
    def inicio(self, **kw):
        if not is_active(request.env):
            return super().inicio(**kw)
        return self._landing()

    def _landing(self, error="", status=200):
        env = request.env
        user = env.user
        current = ""
        if not user._is_public():
            current = user.name
        ok = bool(request.session.get(SESSION_OK))
        # 19.0.1.3.0: the user's own roles first (a production pass, or the
        # practice user he is logged in as), highlighted
        mine = self._own_roles(user)
        by_key = {r[0]: r for r in ROLES}
        ordered = [by_key[k] for k in landing_order([r[0] for r in ROLES], mine)]
        values = {
            "roles": [{"key": k, "label": label, "hint": hint, "mio": k in mine}
                      for k, label, hint, _x, _u in ordered],
            "con_pase": bool(request.session.get(SESSION_ROLES) is not None and ok),
            "extra": [{"key": k, "label": label} for k, label, _h, _x, _u in EXTRA_ROLES],
            "clientes": [{"key": k, "label": label, "hint": hint}
                         for k, label, hint, _x, _u in CUSTOMER_ROLES],
            "visitante": VISITOR_KEY,
            "code_ok": ok,
            "error": error,
            "current": current,
            "datos": self._practice_data() if ok else {},
            "empresa": env.company.name,
        }
        response = request.render("distri_practica.landing", values)
        response.status_code = status
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers[LANDING_HEADER] = "landing"
        return response

    def _own_roles(self, user):
        roles = request.session.get(SESSION_ROLES)
        if isinstance(roles, list) and roles:
            return [r for r in roles if r in {k[0] for k in ROLES}]
        if user._is_public():
            return []
        for key, _label, _hint, xmlid, _url in ROLES + EXTRA_ROLES:
            practice_user = request.env.ref(xmlid, raise_if_not_found=False)
            if practice_user and practice_user.id == user.id:
                return ["repartidor" if key.startswith("repartidor") else key]
        return []

    @http.route("/practica/pase", type="http", auth="public", methods=["GET"],
                website=True, sitemap=False)
    def pase(self, t="", **kw):
        """19.0.1.3.0: «Ir a practicar» from production with a signed pass.
        Valid (key file present, signature, not expired, first use): the
        session counts as «code given» and keeps the pass's roles, then the
        landing. Anything else: the landing as before, asking the code."""
        try:
            from odoo.addons.distri_pedido.controllers.practica_pase import verify_pass
        except ImportError:  # distri_pedido older than 19.0.1.129.42
            return request.redirect("/", 303)
        env = request.env
        if not is_active(env):
            return request.redirect("/", 303)
        key = pass_key()
        if not key:
            return request.redirect("/", 303)
        ip = _client_ip()
        if _too_many_fails(ip):
            return self._landing(error="Demasiados intentos. Probá de nuevo en unos minutos.",
                                 status=429)
        data = verify_pass(key, t or "")
        if not data or not take_pass_once(env, data["nonce"], data["expiry"]):
            _add_fail(ip)
            _logger.info("distri_practica: invalid, expired or used pass from %s", ip)
            return self._landing(error="El enlace para practicar ya se usó o venció. Volvé a "
                                       "tocar «Ir a practicar» en Capacitación, o escribí el código.",
                                 status=403)
        request.session[SESSION_OK] = True
        request.session[SESSION_ROLES] = data["roles"]
        _logger.info("distri_practica: %s entered with a production pass (%s)", ip,
                     ",".join(data["roles"]) or "-")
        response = request.redirect("/", 303)
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def _practice_data(self):
        """Today's receipt codes of the practice routes on the street, so the
        driver can practice «Entregado con código»."""
        env = request.env
        drivers = staff_practice_users(env)
        routes = env["distri.route"].sudo().search([
            ("kind", "=", "route"), ("state", "=", "on_route"), ("driver_id", "in", drivers.ids),
        ])
        try:
            cases = json.loads(env["ir.config_parameter"].sudo().get_param(PARAM_CASES) or "{}")
        except ValueError:
            cases = {}
        codes = []
        for stop in routes.stop_ids.sorted(lambda s: (s.route_id.id, s.sequence, s.id)):
            order = stop.order_id
            if stop.state != "pending" or not order.distri_receipt_code:
                continue
            codes.append({"route": stop.route_id.name, "order": order.name,
                          "driver": stop.route_id.driver_id.name or "",
                          "case": cases.get(str(order.id), ""),
                          "partner": order.partner_id.name, "code": order.distri_receipt_code})
        return {"codes": codes}

    # csrf=False: after the nightly reset (new database.secret) a browser that
    # kept its old session got «Session expired (invalid CSRF token)» on every
    # role button. A forged cross-site POST gains nothing: the session cookie is
    # SameSite=Lax, so it arrives without SESSION_OK and still needs the code.
    @http.route("/practica/entrar", type="http", auth="public", methods=["POST"],
                website=True, sitemap=False, csrf=False)
    def entrar(self, rol="", codigo="", **kw):
        env = request.env
        if not is_active(env):
            _logger.warning("distri_practica: role login refused, %s is not '1'", PARAM_ACTIVE)
            return request.make_response("No disponible.", status=403,
                                         headers=[("Content-Type", "text/plain; charset=utf-8")])
        role = ROLE_BY_KEY.get(rol or "")
        if not role and rol != VISITOR_KEY:
            return self._landing(error="Elegí un rol.", status=400)
        if not request.session.get(SESSION_OK):
            ip = _client_ip()
            if _too_many_fails(ip):
                return self._landing(error="Demasiados intentos. Probá de nuevo en unos minutos.",
                                     status=429)
            expected = (env["ir.config_parameter"].sudo().get_param(PARAM_CODE) or "").strip().lower()
            given = (codigo or "").strip().lower()
            if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
                _add_fail(ip)
                _logger.info("distri_practica: wrong access code from %s", ip)
                return self._landing(error="El código no es correcto.", status=403)
        session = request.session
        if rol == VISITOR_KEY:
            roles = session.get(SESSION_ROLES)
            session.logout(keep_db=True)
            session[SESSION_OK] = True
            if isinstance(roles, list):
                session[SESSION_ROLES] = roles
            _logger.info("distri_practica: %s entered as an anonymous visitor", _client_ip())
            return request.redirect(VISITOR_URL, 303)
        user = env.ref(role[3], raise_if_not_found=False)
        user = user.sudo() if user else None
        # staff roles are internal users, the customer role a portal one
        portal = role[0] in CUSTOMER_KEYS
        if (not user or not user.active or bool(user.share) != portal
                or not user.login.startswith("practica.")
                or (portal and user.has_group("base.group_user"))):
            return self._landing(error="Ese usuario de práctica no está disponible.", status=409)
        roles = session.get(SESSION_ROLES)
        session.logout(keep_db=True)
        session["pre_login"] = user.login
        session["pre_uid"] = user.id
        session.finalize(env)
        session[SESSION_OK] = True
        if isinstance(roles, list):
            session[SESSION_ROLES] = roles
        request.update_env(user=user.id)
        _logger.info("distri_practica: %s entered as %s", _client_ip(), user.login)
        return request.redirect(role[4], 303)


def banner_html():
    return BANNER


BANNER = Markup("""<style id="dnp-style">
:root{--dnp-h:28px}
@media (max-width:719px){:root{--dnp-h:44px}}
#dn-practica-banner{position:sticky;top:0;left:0;right:0;z-index:2147483000;box-sizing:border-box;
height:var(--dnp-h);min-height:var(--dnp-h);flex:0 0 var(--dnp-h);overflow:hidden;margin:0;
display:flex;flex-wrap:wrap;align-items:center;justify-content:center;align-content:center;
gap:0 10px;padding:3px 10px;background:#f59e0b;color:#231400;border-bottom:2px solid #b45309;
font:700 13px/1.3 system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
letter-spacing:.01em;text-align:center}
#dn-practica-banner span{white-space:nowrap}
#dn-practica-banner a{color:#231400;text-decoration:underline;white-space:nowrap;font-weight:800}
#dn-practica-banner a:focus-visible{outline:2px solid #231400;outline-offset:2px}
.dn-top,.cab,.rt-bar,.ag-bar,body>.sticky,.sticky{top:var(--dnp-h)!important}
.dn-gear--float{top:calc(var(--dnp-h) + 6px)!important}
@media print{#dn-practica-banner{display:none}}
</style><div id="dn-practica-banner" role="note" aria-label="Entorno de práctica">
<span>ENTORNO DE PRÁCTICA · Nada de esto es real</span>
<span>Se reinicia todas las noches · <a href="/">Cambiar de rol</a></span>
</div>""")
