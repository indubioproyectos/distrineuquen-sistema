"""19.0.1.129.97: put the flattened Odoo Online shops back under their customer.

In Online a customer with several shops was a company with child contacts of
type «delivery». The import into this database made 24 of those 25 children
standalone customers (ref ODOO-<online child id>, no parent), so a shop's
invoices and debt live apart from its customer's. This links each Online
«delivery» child again as a «delivery» contact of its customer here (both
matched by ref ODOO-<online id>), so the account rule of
models/cuenta_local.py adds them up.

Run by scripts/multilocal/relink_locales.py (dry run unless confirmed). Not
imported by the module: nothing here runs on install or update.

A row is skipped, never forced, when linking would change what the shop
already is: a price list other than its customer's, a user (portal or
internal) of its own, its own VAT number, contacts of its own, or a customer
or shop that is missing, archived or ambiguous. Everything core's
commercial-field sync would overwrite on the shop is listed per row.
Online «contact» / «invoice» children are never touched, only listed.
"""
import re
import unicodedata
from collections import defaultdict

ORIGEN = "19.0.1.129.97 relink_locales"
# what the owner reviews besides core's commercial fields (_commercial_fields)
EXTRA_FIELDS = ("property_product_pricelist", "user_id", "distri_tiene_cuenta",
                "distri_cuenta_visible", "distri_cuenta_corriente")


def _by_ref(Partner, online_id):
    """Every partner here imported from that Online id (archived ones too)."""
    return Partner.search(["|", ("ref", "=", "ODOO-%s" % online_id),
                           ("ref", "=like", "ODOO-%s-%%" % online_id)], order="id")


def _show(value):
    if hasattr(value, "_name"):
        return value.display_name if value else "-"
    return value if value not in (False, None, "") else "-"


def plan_row(env, child_online, parent_online, online_type="delivery"):
    """One row: {child, parent, own_balance, parent_balance, overwrites,
    skip (reasons), linked (already done)}."""
    Partner = env["res.partner"].sudo().with_context(active_test=False)
    row = {"child_online": child_online, "parent_online": parent_online,
           "online_type": online_type, "child": Partner, "parent": Partner,
           "own_balance": 0.0, "parent_balance": 0.0, "overwrites": [], "skip": [],
           "linked": False}
    children, parents = _by_ref(Partner, child_online), _by_ref(Partner, parent_online)
    if online_type != "delivery":
        row.update(child=children[:1], parent=parents[:1])
        row["skip"].append("en Online es «%s», no un local: no se toca" % online_type)
        return row
    if len(children) != 1:
        row["skip"].append("local ODOO-%s: %s" % (
            child_online, "no está" if not children else "%d contactos con esa ref" % len(children)))
    if len(parents) != 1:
        row["skip"].append("cliente ODOO-%s: %s" % (
            parent_online, "no está" if not parents else "%d contactos con esa ref" % len(parents)))
    if row["skip"]:
        return row
    child, parent = children, parents
    row.update(child=child, parent=parent)
    if child.parent_id == parent and child.type == "delivery":
        row["linked"] = True
        return row
    row["own_balance"] = child._distri_account_balance()
    row["parent_balance"] = parent._distri_account_balance()
    if child.parent_id:
        row["skip"].append("ya depende de %s" % child.parent_id.display_name)
    if parent.parent_id:
        row["skip"].append("el cliente %s depende de %s" % (parent.name, parent.parent_id.name))
    if not (child.active and parent.active):
        row["skip"].append("archivado (%s)" % ", ".join(
            p.name for p in (child, parent) if not p.active))
    if child.child_ids:
        row["skip"].append("el local tiene contactos propios")
    if child.user_ids:
        row["skip"].append("el local tiene usuario: %s" % ", ".join(child.user_ids.mapped("login")))
    if child.property_product_pricelist != parent.property_product_pricelist:
        row["skip"].append("otra lista de precios (%s / cliente %s)" % (
            _show(child.property_product_pricelist), _show(parent.property_product_pricelist)))
    if child.vat and child.vat != parent.vat:
        row["skip"].append("CUIT propio %s" % child.vat)
    synced = set(Partner._commercial_fields())
    for name in dict.fromkeys(list(Partner._commercial_fields()) + list(EXTRA_FIELDS)):
        if name not in Partner._fields:
            continue
        mine, theirs = child[name], parent[name]
        if hasattr(mine, "_name"):
            same = mine.ids == theirs.ids
        else:
            same = (mine or False) == (theirs or False)
        if not same:
            row["overwrites"].append((Partner._fields[name].string, _show(mine), _show(theirs),
                                      name in synced))
    return row


def link(env, row):
    """Write one planned row: the shop becomes a «delivery» contact of its
    customer (core then syncs the commercial fields to it)."""
    child, parent = row["child"], row["parent"]
    child.write({"parent_id": parent.id, "type": "delivery", "is_company": False})
    body = "Vinculado como local de %s (cuenta única, %s). Saldo propio al vincular: %.2f." % (
        parent.name, ORIGEN, row["own_balance"])
    child.message_post(body=body)
    parent.message_post(body="%s quedó como local de este cliente (%s)." % (child.name, ORIGEN))


def duplicate_groups(env):
    """Top-level customers sharing a normalized name or a phone (last 10
    digits): [(reason, partners)]. Listed for the owner, never changed."""
    Partner = env["res.partner"].sudo()
    customers = Partner.search([("parent_id", "=", False), ("customer_rank", ">", 0),
                                ("distri_generic_partner", "=", False)], order="id")

    def norm(text):
        text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
        return " ".join(re.sub(r"[^A-Z0-9 ]", " ", text.upper()).split())

    names, phones = defaultdict(list), defaultdict(list)
    for p in customers:
        if norm(p.name):
            names[norm(p.name)].append(p)
        for value in {re.sub(r"\D", "", v or "")[-10:]
                      for v in (p.phone, getattr(p, "distri_whatsapp", ""))}:
            if len(value) >= 8:
                phones[value].append(p)
    groups = [("mismo nombre", ps) for ps in names.values() if len(ps) > 1]
    groups += [("mismo teléfono %s" % k, ps) for k, ps in phones.items() if len(ps) > 1]
    return groups


def relink_locales(env, rows, confirm=False, log=print):
    """Plan every (online child, online parent, online type) of `rows`,
    print it and, only with `confirm`, link the rows without a conflict.
    Returns the planned rows."""
    planned = [plan_row(env, *r) for r in rows]
    to_link = [r for r in planned if not r["skip"] and not r["linked"]]
    log("relink_locales: %s on %s" % ("CONFIRMED" if confirm else "DRY RUN", env.cr.dbname))
    for r in planned:
        child, parent = r["child"], r["parent"]
        state = ("YA VINCULADO" if r["linked"] else "OMITIDO" if r["skip"] else
                 "VINCULAR" if confirm else "vincularía")
        log("%-12s ODOO-%s -> ODOO-%s | local %s %s (%s) | cliente %s %s | saldo propio %.2f" % (
            state, r["child_online"], r["parent_online"], child.id or "-", child.name or "-",
            child.street or "sin domicilio", parent.id or "-", parent.name or "-",
            r["own_balance"]))
        for reason in r["skip"]:
            log("    omitido: %s" % reason)
        for label, mine, theirs, synced in r["overwrites"]:
            log("    %s %s: local %s, cliente %s" % (
                "Odoo pisa" if synced else "distinto (queda en el local)", label, mine, theirs))
    expected = {}
    for r in to_link:
        before, total = expected.get(r["parent"], (r["parent_balance"], r["parent_balance"]))
        expected[r["parent"]] = (before, total + r["own_balance"])
    for parent, (before, total) in expected.items():
        log("cliente %s %s: saldo %.2f -> %.2f" % (parent.id, parent.name, before, total))
    if confirm:
        for r in to_link:
            link(env, r)
        env.flush_all()
        for parent, (before, total) in expected.items():
            after = parent._distri_account_balance()
            log("    hecho: %s = %.2f (esperado %.2f)%s" % (
                parent.name, after, total, "" if abs(after - total) < 0.005 else "  <-- DISTINTO"))
    log("filas: %d, a vincular: %d, omitidas: %d, ya vinculadas: %d" % (
        len(planned), len(to_link), len([r for r in planned if r["skip"]]),
        len([r for r in planned if r["linked"]])))
    return planned
