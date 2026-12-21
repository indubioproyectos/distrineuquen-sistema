"""19.0.1.129.135: faster catalog.

- Lists based on another list price in batch (models/precios_lote.py): the
  same prices as Odoo's own path, with far fewer rule searches.
- WebP product photos are stored as JPEG, so Odoo resizes them
  (models/foto_sin_webp.py).
- The catalog thumbnails carry «unique» (long browser cache).
Synthetic data only.
"""
import base64
import io

from odoo import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.distri_pedido.controllers.main import TomaDePedidos
from odoo.addons.distri_pedido.models.precios_lote import rules_memo

TAGS = ("post_install", "-at_install", "distri_v129_135")


def _webp(size=(600, 600)):
    from PIL import Image, WebPImagePlugin  # noqa: F401  (registers the WEBP writer)
    im = Image.new("RGBA", size, (200, 30, 30, 255))
    out = io.BytesIO()
    im.save(out, "WEBP", quality=95)
    return out.getvalue()


@tagged(*TAGS)
class TestV129135PreciosLote(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Categ = cls.env["product.category"]
        cls.padre = Categ.create({"name": "Padre 135"})
        cls.hija = Categ.create({"name": "Hija 135", "parent_id": cls.padre.id})
        Tmpl = cls.env["product.template"]
        cls.productos = Tmpl.create([
            {"name": "P135 %s" % i, "list_price": 100.0 + i,
             "categ_id": (cls.hija if i % 2 else cls.padre).id}
            for i in range(12)]).product_variant_ids
        Pricelist = cls.env["product.pricelist"]
        cls.base = Pricelist.create({"name": "Base 135", "item_ids": [
            Command.create({"applied_on": "2_product_category", "categ_id": cls.padre.id,
                            "compute_price": "percentage", "percent_price": 10}),
            Command.create({"applied_on": "1_product",
                            "product_tmpl_id": cls.productos[3].product_tmpl_id.id,
                            "compute_price": "fixed", "fixed_price": 7.0}),
            Command.create({"applied_on": "1_product", "min_quantity": 6,
                            "product_tmpl_id": cls.productos[4].product_tmpl_id.id,
                            "compute_price": "fixed", "fixed_price": 5.0}),
        ]})
        cls.derivada = Pricelist.create({"name": "Derivada 135", "item_ids": [
            Command.create({"applied_on": "0_product_variant", "product_id": cls.productos[5].id,
                            "compute_price": "fixed", "fixed_price": 1.0}),
            Command.create({"applied_on": "3_global", "compute_price": "formula",
                            "base": "pricelist", "base_pricelist_id": cls.base.id,
                            "price_discount": -20}),
        ]})

    def _precios(self, cantidad):
        return self.derivada._get_products_price(self.productos, cantidad)

    def test_same_prices_as_odoo_with_fewer_searches(self):
        for cantidad in (1.0, 6.0, 12.0):
            self.env.invalidate_all()
            c0 = self.env.cr.sql_log_count
            plain = self._precios(cantidad)
            plain_q = self.env.cr.sql_log_count - c0
            self.env.invalidate_all()
            c0 = self.env.cr.sql_log_count
            with rules_memo(self.productos):
                memo = self._precios(cantidad)
            memo_q = self.env.cr.sql_log_count - c0
            self.assertEqual(memo, plain, "qty %s" % cantidad)
            self.assertLess(memo_q, plain_q, "qty %s" % cantidad)
        # the rules really apply (not a trivial equality)
        precios = self._precios(6.0)
        self.assertAlmostEqual(precios[self.productos[5].id], 1.0)
        self.assertAlmostEqual(precios[self.productos[3].id], 7.0 * 1.2)
        self.assertAlmostEqual(precios[self.productos[4].id], 5.0 * 1.2)

    def test_a_product_outside_the_batch_takes_the_plain_search(self):
        otro = self.env["product.template"].create({
            "name": "Fuera 135", "list_price": 50.0, "categ_id": self.padre.id}).product_variant_id
        with rules_memo(self.productos):
            precio = self.derivada._get_products_price(otro, 1.0)[otro.id]
        self.assertAlmostEqual(precio, 50.0 * 0.9 * 1.2)

    def test_the_memo_ends_with_the_block(self):
        from odoo.addons.distri_pedido.models import precios_lote
        with rules_memo(self.productos):
            self.assertIsNotNone(precios_lote._MEMO.get())
        self.assertIsNone(precios_lote._MEMO.get())


@tagged(*TAGS)
class TestV129135Fotos(TransactionCase):

    def test_a_webp_photo_is_stored_as_jpeg_and_resized(self):
        tmpl = self.env["product.template"].create({
            "name": "Foto 135", "image_1920": base64.b64encode(_webp())})
        raw = base64.b64decode(tmpl.image_1920)
        self.assertEqual(raw[:3], b"\xff\xd8\xff", "a JPEG")
        thumb = base64.b64decode(tmpl.image_128)
        from PIL import Image
        self.assertLessEqual(max(Image.open(io.BytesIO(thumb)).size), 128)
        tmpl.write({"image_1920": base64.b64encode(_webp((300, 200)))})
        self.assertEqual(base64.b64decode(tmpl.image_1920)[:3], b"\xff\xd8\xff")

    def test_other_photos_are_left_alone(self):
        from PIL import Image
        out = io.BytesIO()
        Image.new("RGB", (40, 40), (0, 120, 0)).save(out, "PNG")
        png = out.getvalue()
        tmpl = self.env["product.template"].create({
            "name": "PNG 135", "image_1920": base64.b64encode(png)})
        self.assertEqual(base64.b64decode(tmpl.image_1920)[:4], b"\x89PNG")

    def test_catalog_thumbnail_has_unique(self):
        tmpl = self.env["product.template"].create({"name": "Unique 135"})
        url = TomaDePedidos._foto_catalogo(tmpl)
        self.assertTrue(url.startswith("/web/image/product.template/%s/image_128?unique=" % tmpl.id))
        self.assertNotEqual(url.rsplit("=", 1)[1], "0")
