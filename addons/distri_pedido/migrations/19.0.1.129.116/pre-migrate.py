"""19.0.1.129.116, idempotent: before the unique «Ruta N» of the day
(distri.route `_day_number_unique`, models/planificacion.py) is added, a
repeated (company, date, day_number) left by two creations at once keeps
its oldest route; the others take the next free numbers of that day, and
their stored name follows («Ruta N · dd/mm»). Production (129.109) has no
day_number yet: nothing to do there."""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""SELECT 1 FROM information_schema.columns
                  WHERE table_name = 'distri_route' AND column_name = 'day_number'""")
    if not cr.fetchone():
        return
    cr.execute("""
        SELECT id, company_id, date FROM (
            SELECT id, company_id, date,
                   row_number() OVER (PARTITION BY company_id, date, day_number ORDER BY id) AS n
              FROM distri_route WHERE day_number IS NOT NULL) t
         WHERE n > 1 ORDER BY id""")
    for route_id, company_id, day in cr.fetchall():
        cr.execute("""SELECT coalesce(max(day_number), 0) + 1 FROM distri_route
                       WHERE company_id = %s AND date = %s""", (company_id, day))
        number = cr.fetchone()[0]
        cr.execute("""UPDATE distri_route
                         SET day_number = %s, name = 'Ruta ' || %s || ' · ' || to_char(date, 'DD/MM')
                       WHERE id = %s""", (number, number, route_id))
        _logger.info("distri.route %s: repeated «Ruta N» of %s renumbered to %s",
                     route_id, day, number)
