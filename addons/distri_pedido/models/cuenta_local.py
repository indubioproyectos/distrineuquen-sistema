"""19.0.1.129.97 (owner, 01/12): one account per customer with several shops.

In Odoo Online a customer with more than one shop was a company with child
contacts of type «delivery»; its invoices went to «Parent, Shop» and the
debt rolled up to the commercial partner. Every balance of this module
(the statement, `_distri_account_balance`, the bulk balances of «Contactos»
and the debtor list) now counts the items of the customer AND of every
contact whose commercial partner it is: a shop's own invoice is the
customer's debt.

A customer without such contacts reads exactly the same items as before:
its family is itself.
"""
from collections import defaultdict

LOCAL_LABEL = "Local: %s"


def account_owners(env, partner_ids):
    """{partner id: set of the given ids whose account it feeds}.

    Each given id feeds its own account; a contact whose commercial partner
    is one of the given ids (a shop, archived ones included) also feeds that
    one. A child id given on its own keeps reading its own items, as
    before."""
    ids = sorted({int(i) for i in partner_ids if i})
    owners = defaultdict(set)
    for pid in ids:
        owners[pid].add(pid)
    if not ids:
        return owners
    env["res.partner"].flush_model(["commercial_partner_id"])
    env.cr.execute("SELECT id, commercial_partner_id FROM res_partner"
                   " WHERE commercial_partner_id = ANY(%s) AND id != commercial_partner_id",
                   [ids])
    for pid, commercial_id in env.cr.fetchall():
        owners[pid].add(commercial_id)
    return owners


def account_family_ids(partner):
    """The ids whose items make the account of `partner` (itself first)."""
    family = account_owners(partner.env, [partner.id])
    return [partner.id] + sorted(pid for pid in family if pid != partner.id)


def local_concept(partner, member, concept):
    """The statement's description of an item of `member`: «Local: SHOP ·
    concept» when the item belongs to one of the customer's shops."""
    if not member or member.id == partner.id:
        return concept
    label = LOCAL_LABEL % (member.name or "")
    return " · ".join(x for x in (label, concept) if x)
