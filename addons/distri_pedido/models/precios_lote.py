"""19.0.1.129.135: batch pricing without one rule search per product.

A list whose rules are based on another list (the «mayorista» ones) makes
Odoo price each product of the base list on its own
(product.pricelist.item._compute_base_price → _get_product_price), so a
catalog of ~620 products ran ~1700 searches of product.pricelist.item
(1.5–2.5 s for /nueva-venta/catalogo).

Inside `rules_memo(products)` each list searches its rules once, for every
product of the batch, and answers every later call of the same list and
date from that superset. That is exact: `_compute_price_rule` still picks the
first rule with `_is_applicable_for(product, qty)` (product, template,
category and minimum quantity), in the same order, and the date stays in
the domain (part of the memo key). A call with a product outside the batch
goes to the plain search.
"""
import contextlib
import contextvars

from odoo import models

_MEMO = contextvars.ContextVar("distri_pricelist_rules_memo", default=None)


@contextlib.contextmanager
def rules_memo(products):
    """Memoize pricelist rules for `products` (product.product) meanwhile."""
    token = _MEMO.set({"products": products, "ids": set(products.ids), "rules": {}})
    try:
        yield
    finally:
        _MEMO.reset(token)


class ProductPricelistRulesMemo(models.Model):
    _inherit = "product.pricelist"

    def _get_applicable_rules(self, products, date, **kwargs):
        memo = _MEMO.get()
        if (memo is None or not self or products._name != "product.product"
                or kwargs or not set(products.ids) <= memo["ids"]):
            return super()._get_applicable_rules(products, date, **kwargs)
        self.ensure_one()
        key = (self.id, date)
        rules = memo["rules"].get(key)
        if rules is None:
            rules = super()._get_applicable_rules(memo["products"], date)
            memo["rules"][key] = rules
        return rules
