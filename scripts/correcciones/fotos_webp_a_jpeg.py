"""One-off (21/12/2026): the product photos stored as WebP become JPEG on
white, so Odoo resizes them (19.0.1.129.135, models/foto_sin_webp.py does
it for new photos). Dry run by default; COMMIT=1 writes.

  docker exec -i [-e COMMIT=1] odoo-lab-odoo-1 odoo shell -d distri_lab \
      --no-http --log-level=error < scripts/correcciones/fotos_webp_a_jpeg.py
"""
import base64
import io
import os

from PIL import Image, WebPImagePlugin

COMMIT = os.environ.get("COMMIT") == "1"
Att = env["ir.attachment"].sudo()
atts = Att.search([("res_model", "=", "product.template"), ("res_field", "=", "image_1920"),
                   ("mimetype", "=", "image/webp")])
print("WebP photos:", len(atts))
antes = despues = 0
hechos = fallidos = 0
for att in atts:
    tmpl = env["product.template"].sudo().browse(att.res_id).with_context(active_test=False)
    if not tmpl.exists():
        continue
    raw = att.raw
    try:
        im = WebPImagePlugin.WebPImageFile(io.BytesIO(raw))
        im.load()
        rgba = im.convert("RGBA")
    except Exception as exc:  # noqa: BLE001
        fallidos += 1
        print("  unreadable", tmpl.id, tmpl.name, exc)
        continue
    fondo = Image.new("RGB", rgba.size, (255, 255, 255))
    fondo.paste(rgba, mask=rgba.split()[3])
    out = io.BytesIO()
    fondo.save(out, "JPEG", quality=90, optimize=True)
    t128 = Att.search([("res_model", "=", "product.template"), ("res_field", "=", "image_128"),
                       ("res_id", "=", tmpl.id)], limit=1)
    antes += t128.file_size or 0
    if COMMIT:
        tmpl.write({"image_1920": base64.b64encode(out.getvalue())})
        env.flush_all()
        t128 = Att.search([("res_model", "=", "product.template"), ("res_field", "=", "image_128"),
                           ("res_id", "=", tmpl.id)], limit=1)
        despues += t128.file_size or 0
    hechos += 1
print("converted:", hechos, "unreadable:", fallidos)
print("image_128 total before: %.1f KB" % (antes / 1024))
if COMMIT:
    print("image_128 total after: %.1f KB" % (despues / 1024))
    env.cr.commit()
    print("COMMITTED")
else:
    env.cr.rollback()
    print("DRY RUN (nothing written)")
