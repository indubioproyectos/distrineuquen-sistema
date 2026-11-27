"""19.0.1.129.60, idempotent (a second run, or an already integer column,
changes nothing).

distri_route.trip was a Selection («1» / «2», varchar) and is now an
Integer with no upper limit (pasar-pedido, slice S0). Before the new column
type loads, the text is cast: digits become that number (below 1 becomes
1); NULL, empty and anything that is not a whole number become 1, the
default, so the NOT NULL and the CHECK(trip >= 1) of the new field hold.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        SELECT data_type FROM information_schema.columns
         WHERE table_schema = current_schema()
           AND table_name = 'distri_route' AND column_name = 'trip'""")
    row = cr.fetchone()
    if not row or row[0] == "integer":
        return
    cr.execute("""
        ALTER TABLE distri_route ALTER COLUMN trip DROP DEFAULT,
          ALTER COLUMN trip TYPE integer USING (
            CASE WHEN trip ~ '^\\s*[0-9]{1,9}\\s*$'
                 THEN GREATEST(btrim(trip)::integer, 1) ELSE 1 END)""")
    cr.execute("UPDATE distri_route SET trip = 1 WHERE trip IS NULL")
    _logger.info("19.0.1.129.60: distri_route.trip converted to integer")
