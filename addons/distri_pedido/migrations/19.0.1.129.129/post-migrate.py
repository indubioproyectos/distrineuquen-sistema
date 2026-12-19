"""19.0.1.129.129, idempotent: the guides of a parcel already notified
(«Avisar por WhatsApp» / «Marcar avisado» before this version) count as
sent to the customer, with the parcel's date and user, so «Guías de
encomiendas › Sin enviar» starts with the ones nobody told. Only the new
columns of distri.parcel.guide are written."""
import logging

_logger = logging.getLogger(__name__)


def marcar_enviadas(cr):
    cr.execute("""
        UPDATE distri_parcel_guide g
           SET wa_sent_at = COALESCE(p.notified_at, p.write_date),
               wa_sent_by_id = p.notified_by_id
          FROM distri_parcel p
         WHERE g.parcel_id = p.id AND p.notified AND g.wa_sent_at IS NULL""")
    return cr.rowcount


def migrate(cr, version):
    if not version:
        return
    _logger.info("19.0.1.129.129: %s guides of notified parcels marked as sent",
                 marcar_enviadas(cr))
