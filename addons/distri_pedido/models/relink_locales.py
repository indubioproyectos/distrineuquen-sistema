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
Online «contact» / «invoice» children are not linked from the Online list.

Owner decisions (01/12), passed by the script:
- `pricelist_ok`: customers whose Online shops take the customer's price
  list (REYES MARRONI);
- `owner_rows`: (child id, parent id, type, archive) by the ids of this
  database: Online invoice addresses kept active as «invoice», and
  confirmed duplicates linked under the kept customer, archived when it is
  the same person (type «other», its address stays) or active «delivery»
  when it is another address. A different price list or an own VAT number
  do not stop these rows (the VAT is noted in the chatter); a user does.
  Nothing posted is rewritten: no partner merge, the duplicate's items stay
  on it and count for the kept customer (models/cuenta_local.py, archived
  contacts included). Before it is archived, a duplicate hands the kept
  customer its WhatsApp and phone when he has none, and its street and town
  when he has no street; a different value on the kept customer stays and
  is reported;
- `deny`: ids never linked nor used as a customer, whatever the lists say.
"""
import re
import unicodedata
from collections import defaultdict

ORIGEN = "19.0.1.129.97 relink_locales"
# what the owner reviews besides core's commercial fields (_commercial_fields)
EXTRA_FIELDS = ("property_product_pricelist", "user_id", "distri_tiene_cuenta",
                "distri_cuenta_visible", "distri_cuenta_corriente")
# an archived duplicate first hands the kept customer what he lacks; the
# address only when he has none (street and town together)
COPY_FIELDS = ("distri_whatsapp", "phone")
ADDRESS_FIELDS = ("street", "city")


def _by_ref(Partner, online_id):
    """Every partner here imported from that Online id (archived ones too)."""
    return Partner.search(["|", ("ref", "=", "ODOO-%s" % online_id),
                           ("ref", "=like", "ODOO-%s-%%" % online_id)], order="id")


def _show(value):
    if hasattr(value, "_name"):
        return value.display_name if value else "-"
    return value if value not in (False, None, "") else "-"


def _row(label, child, parent, kind, archive=False, owner=False):
    return {"label": label, "child": child, "parent": parent, "type": kind,
            "archive": archive, "owner": owner, "own_balance": 0.0, "parent_balance": 0.0,
            "overwrites": [], "skip": [], "notes": [], "linked": False, "copy": {}}


def _plan_copy(row):
    """What the archived duplicate hands the kept customer (`row["copy"]`):
    only into empty fields; a different non-empty value is a note."""
    child, parent = row["child"], row["parent"]
    wanted = [f for f in COPY_FIELDS if f in child._fields]
    if not parent.street:
        wanted += list(ADDRESS_FIELDS)
    for name in wanted:
        mine, theirs = child[name], parent[name]
        if not mine:
            continue
        if not theirs:
            row["copy"][name] = mine
        elif theirs != mine and name in COPY_FIELDS:
            row["notes"].append("conflicto %s: el duplicado tiene %s, el cliente %s (queda el "
                                "del cliente)" % (child._fields[name].string, mine, theirs))


def _check(row, deny, pricelist_ok):
    """The conflicts of a resolved row (`row["skip"]`), what core's sync
    overwrites (`row["overwrites"]`) and the balances."""
    child, parent = row["child"], row["parent"]
    Partner = child.browse()
    blocked = [p for p in (child, parent) if p.id in deny]
    if blocked:
        row["skip"].append("en la lista de no tocar: %s" % ", ".join(
            "%s %s" % (p.id, p.name) for p in blocked))
        return row
    if (child.parent_id == parent and child.type == row["type"]
            and child.active == (not row["archive"])):
        row["linked"] = True
        return row
    row["own_balance"] = child._distri_account_balance()
    row["parent_balance"] = parent._distri_account_balance()
    if child == parent:
        row["skip"].append("es el mismo contacto")
    if child.parent_id and child.parent_id != parent:
        row["skip"].append("ya depende de %s" % child.parent_id.display_name)
    if parent.parent_id:
        row["skip"].append("el cliente %s depende de %s" % (parent.name, parent.parent_id.name))
    if not parent.active:
        row["skip"].append("el cliente %s está archivado" % parent.name)
    if not child.active and not row["archive"]:
        row["skip"].append("el local %s está archivado" % child.name)
    if child.with_context(active_test=False).child_ids:
        row["skip"].append("tiene contactos propios")
    users = child.with_context(active_test=False).user_ids
    if users:
        row["skip"].append("tiene usuario: %s" % ", ".join(users.mapped("login")))
    if child.property_product_pricelist != parent.property_product_pricelist:
        why = "otra lista de precios (%s / cliente %s)" % (
            _show(child.property_product_pricelist), _show(parent.property_product_pricelist))
        if row["owner"] or parent.id in pricelist_ok:
            row["notes"].append(why + ": aprobado por el dueño, queda la del cliente")
        else:
            row["skip"].append(why)
    if child.vat and child.vat != parent.vat:
        why = "CUIT propio %s" % child.vat
        if row["owner"]:
            row["notes"].append(why + ": aprobado por el dueño, se borra del duplicado y "
                                      "queda anotado en su historial")
        else:
            row["skip"].append(why)
    if row["archive"]:
        _plan_copy(row)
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


def plan_row(env, child_online, parent_online, online_type="delivery", deny=(),
             pricelist_ok=(), owner_children=()):
    """One Online row (online child id, online parent id, online type),
    resolved by ref ODOO-<id>: only «delivery» children are linked."""
    Partner = env["res.partner"].sudo().with_context(active_test=False)
    children, parents = _by_ref(Partner, child_online), _by_ref(Partner, parent_online)
    row = _row("ODOO-%s -> ODOO-%s" % (child_online, parent_online), children[:1],
               parents[:1], "delivery")
    if online_type != "delivery":
        row["skip"].append(
            "en Online es «%s»: %s" % (online_type, "lo resuelve la lista del dueño"
                                       if children[:1].id in owner_children else "no se toca"))
        return row
    if len(children) != 1:
        row["skip"].append("local ODOO-%s: %s" % (
            child_online, "no está" if not children else "%d contactos con esa ref" % len(children)))
    if len(parents) != 1:
        row["skip"].append("cliente ODOO-%s: %s" % (
            parent_online, "no está" if not parents else "%d contactos con esa ref" % len(parents)))
    if row["skip"]:
        return row
    return _check(row, set(deny), set(pricelist_ok))


def plan_owner_row(env, child_id, parent_id, kind, archive=False, deny=()):
    """One row decided by the owner, by the ids of this database: link
    `child_id` under `parent_id` as `kind`, archived when `archive` (the
    same person twice), active when it is another address or an Online
    invoice address."""
    Partner = env["res.partner"].sudo().with_context(active_test=False)
    child, parent = Partner.browse(child_id).exists(), Partner.browse(parent_id).exists()
    row = _row("dueño: %s -> %s" % (child_id, parent_id), child, parent, kind, archive, True)
    if not (child and parent):
        row["skip"].append("no está: %s" % ", ".join(
            str(i) for i, p in ((child_id, child), (parent_id, parent)) if not p))
        return row
    return _check(row, set(deny), ())


def link(env, row):
    """Write one planned row: the contact goes under its customer (core then
    syncs the commercial fields to it), archived when the row says so."""
    child, parent = row["child"], row["parent"]
    old_vat = child.vat
    copied = []
    # an earlier row of the same run may have filled it: never overwrite
    copy = {k: v for k, v in row["copy"].items() if not parent[k]}
    if copy:
        parent.write(copy)
        copied = ["%s: %s" % (parent._fields[k].string, v) for k, v in copy.items()]
        parent.message_post(body="Datos tomados del duplicado %s (%s): %s." % (
            child.name, child.id, "; ".join(copied)))
    row["copied"] = copied
    if old_vat and old_vat != parent.vat:
        # an owner row (others are skipped): core refuses to put a contact
        # with items under a customer with another VAT number; it is taken
        # off first and the old one goes to the chatter below
        child.write({"vat": parent.vat or False})
    child.write({"parent_id": parent.id, "type": row["type"], "is_company": False})
    if row["archive"]:
        child.active = False
    what = ("archivado como duplicado" if row["archive"] else
            "dirección de facturación" if row["type"] == "invoice" else "local")
    body = "Vinculado a %s (%s; cuenta única, %s). Saldo propio al vincular: %.2f.%s" % (
        parent.name, what, ORIGEN, row["own_balance"],
        (" CUIT que tenía: %s." % old_vat) if old_vat and old_vat != child.vat else "")
    child.message_post(body=body)
    parent.message_post(body="%s (%s) quedó vinculado a este cliente: %s (%s)." % (
        child.name, child.id, what, ORIGEN))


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


def relink_locales(env, rows, confirm=False, log=print, owner_rows=(), deny=(),
                   pricelist_ok=()):
    """Plan the Online rows `rows` ((online child, online parent, online
    type)) and the owner's rows `owner_rows` ((child id, parent id, type,
    archive)), print them and, only with `confirm`, write the rows without a
    conflict. `deny`: ids never linked nor used as a customer. `pricelist_ok`:
    customers whose shops may take the customer's price list. Returns the
    planned rows."""
    owner_children = {r[0] for r in owner_rows}
    planned = [plan_row(env, *r, deny=deny, pricelist_ok=pricelist_ok,
                        owner_children=owner_children) for r in rows]
    planned += [plan_owner_row(env, *r, deny=deny) for r in owner_rows]
    to_link = [r for r in planned if not r["skip"] and not r["linked"]]
    log("relink_locales: %s on %s" % ("CONFIRMED" if confirm else "DRY RUN", env.cr.dbname))
    for r in planned:
        child, parent = r["child"], r["parent"]
        state = ("YA VINCULADO" if r["linked"] else "OMITIDO" if r["skip"] else
                 ("VINCULAR" if confirm else "vincularía")
                 + (" y archivar" if r["archive"] else ""))
        log("%-12s %s | %s %s %s (%s) | cliente %s %s | saldo propio %.2f" % (
            state, r["label"], r["type"], child.id or "-", child.name or "-",
            child.street or "sin domicilio", parent.id or "-", parent.name or "-",
            r["own_balance"]))
        for reason in r["skip"]:
            log("    omitido: %s" % reason)
        for note in r["notes"]:
            log("    nota: %s" % note)
        for name, value in r["copy"].items():
            log("    pasa al cliente %s: %s" % (child._fields[name].string, value))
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
            if r["copy"] and len(r["copied"]) != len(r["copy"]):
                log("    %s: el cliente ya tenía parte de los datos, no se pisaron" % r["label"])
        env.flush_all()
        for parent, (before, total) in expected.items():
            after = parent._distri_account_balance()
            log("    hecho: %s = %.2f (esperado %.2f)%s" % (
                parent.name, after, total, "" if abs(after - total) < 0.005 else "  <-- DISTINTO"))
    log("filas: %d, a vincular: %d, omitidas: %d, ya vinculadas: %d" % (
        len(planned), len(to_link), len([r for r in planned if r["skip"]]),
        len([r for r in planned if r["linked"]])))
    return planned
