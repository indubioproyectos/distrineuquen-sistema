"""19.0.1.129.128, idempotent: every dispatched parcel gets its guide 1
(distri.parcel.guide) from the parcel's own photo, number, OCR and files,
so the parcels dispatched before keep working with several guides. The
attachments on the order and the route are shared, not copied. Only the new
table is written: no parcel, order, expense or balance changes."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def crear_guias(env):
    """Guide 1 for each parcel without guides. Returns how many were made."""
    Guide = env["distri.parcel.guide"].with_context(distri_guide_sync=True)
    parcels = env["distri.parcel"].with_context(active_test=False).search([]).filtered(
        lambda p: not p.guide_ids)
    for parcel in parcels:
        Guide.create({
            "parcel_id": parcel.id, "sequence": 1, "uuid": "parcel-%s-1" % parcel.id,
            "photo": parcel.photo, "guide_number": parcel.guide_number,
            "guide_number_read": parcel.guide_number_read,
            "ocr_state": parcel.ocr_state or "done", "ocr_text": parcel.ocr_text,
            "order_attachment_id": parcel.order_attachment_id.id,
            "route_attachment_id": parcel.route_attachment_id.id,
        })
        _logger.info("distri.parcel %s (%s): guide 1 «%s»%s", parcel.id, parcel.order_id.name,
                     parcel.guide_number or "-", "" if parcel.photo else " without a photo")
    return len(parcels)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    _logger.info("19.0.1.129.128: %s parcels got their guide 1", crear_guias(env))
