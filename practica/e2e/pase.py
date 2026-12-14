"""Practice passes for the automated tests (e2e/probar.py, estres/*).

distri_practica 19.0.1.4.0 only lets in a browser that arrived with a
production pass («Capacitación» → «Ir a practicar»). The tests get in the
same way: they mint real passes with the same code production uses
(distri_pedido controllers/practica_pase.make_pass) and the same shared key
(the practice key file, /etc/odoo/distri_practica_pase.key in the container,
practica/config/distri_practica_pase.key on the host, written by
scripts/practica/configurar_pase.sh). Minting runs inside the odoo-practica
container, so the key never leaves it and never reaches argv or output
other than inside the passes themselves. No backdoor in the module.

    from pase import mint, pass_path
    tokens = mint(5)                    # five single-use passes, no roles
    client.req("GET", pass_path(tokens[0]))   # the session is now inside
"""
import json
import subprocess
import urllib.parse

CONTAINER = "odoo-practica"

_MINT = r"""
import json, sys
from odoo.tools import config
config.parse_config(["-c", "/etc/odoo/odoo.conf", "--log-level=warn"])
from odoo.addons.distri_pedido.controllers.practica_pase import make_pass
args = json.loads(sys.argv[1])
with open("/etc/odoo/distri_practica_pase.key", encoding="utf-8") as handle:
    key = handle.read().strip()
print("PASES " + json.dumps([make_pass(key, args["roles"]) for _ in range(args["n"])]))
"""


def mint(n=1, roles=()):
    """n fresh single-use passes (valid 10 minutes) for these role keys."""
    out = subprocess.run(
        ["docker", "exec", "-i", CONTAINER, "python3", "-c", _MINT,
         json.dumps({"n": int(n), "roles": list(roles)})],
        check=True, capture_output=True, text=True, timeout=120).stdout
    for line in out.splitlines():
        if line.startswith("PASES "):
            return json.loads(line[len("PASES "):])
    raise RuntimeError("no passes minted (is the practice key file configured?)")


def pass_path(token):
    return "/practica/pase?t=" + urllib.parse.quote(token, safe="")
