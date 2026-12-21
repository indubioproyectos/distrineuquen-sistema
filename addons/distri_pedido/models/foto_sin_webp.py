"""19.0.1.129.135: product photos are never kept as WebP.

Odoo loads only a few Pillow plugins (odoo/tools/image.py), WebP not among
them, so it cannot resize a WebP photo: image_1920 down to image_128 all
kept the original (up to 231 KB for a 128 px thumbnail of the catalog).
A WebP photo is turned into a JPEG on white (product photos; transparency
becomes the page's white) before Odoo stores it, so every size is resized
as with any JPEG. Anything else is left alone.
"""
import base64
import io
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

JPEG_QUALITY = 90


def _es_webp(raw):
    return len(raw) > 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"


def webp_a_jpeg(raw):
    """JPEG bytes of a WebP image (bytes), or None if it is not one or
    cannot be read."""
    if not raw or not _es_webp(raw):
        return None
    from PIL import Image, WebPImagePlugin
    try:
        im = WebPImagePlugin.WebPImageFile(io.BytesIO(raw))
        im.load()
        rgba = im.convert("RGBA")
    except Exception:  # noqa: BLE001
        _logger.warning("Foto WebP ilegible: se deja como está")
        return None
    fondo = Image.new("RGB", rgba.size, (255, 255, 255))
    fondo.paste(rgba, mask=rgba.split()[3])
    out = io.BytesIO()
    fondo.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)
    return out.getvalue()


def _sin_webp(vals):
    value = vals.get("image_1920")
    if not value or not isinstance(value, (str, bytes)):
        return vals
    try:
        raw = base64.b64decode(value)
    except Exception:  # noqa: BLE001
        return vals
    jpeg = webp_a_jpeg(raw)
    if jpeg is None:
        return vals
    return dict(vals, image_1920=base64.b64encode(jpeg))


class ProductTemplateSinWebp(models.Model):
    _inherit = "product.template"

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([_sin_webp(vals) for vals in vals_list])

    def write(self, vals):
        return super().write(_sin_webp(vals))
