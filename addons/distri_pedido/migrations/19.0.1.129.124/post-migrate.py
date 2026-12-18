"""19.0.1.129.124, idempotent: «Bultos por unidad»
(product.template.distri_bultos_por_unidad, models/bultos_por_unidad.py)
for the products sold as a pack of closed boxes, so /armado shows them in
boxes. Set by id, and only when the product still exists and its name
still matches (a renamed or reused id is skipped and logged). Products that
are one closed box («Bulto Kiel x 25 cartones», «Bulto x 30u. …») stay at
1. Only this column changes: no order, invoice, price or balance."""
import logging

_logger = logging.getLogger(__name__)

# product_template id: (boxes per unit, ILIKE guard on the name)
BULTOS_POR_UNIDAD = {
    921: (10, "%Corona 710%10 bultos%"),
    697: (10, "%10 Bultos%Parrales TINTO%"),
    698: (10, "%10 Pack Andes 473%"),
    1041: (10, "%Jugazo Super Cremoso%10 cajas%"),
    695: (10, "%10 bultos%Balbo 1125%"),
    692: (10, "%10 bultos%Schneider 710%"),
    699: (10, "%10 Pack Andes 710%"),
    693: (10, "%10 bultos%Otro Loco%"),
    690: (10, "%10 bultos%Heineken%473%"),
    983: (10, "%Fernet Branca 750%10 bultos%"),
    691: (10, "%10 bultos%Quilmes 710%"),
    696: (10, "%10 Bultos%Parrales BLANCO%"),
    694: (10, "%10 bultos%SKY Cosmic%"),
    1172: (100, "%Palet%Balbo 1125%100 bultos%"),
    700: (75, "%75 Bultos Fernet Branca%"),
}


def aplicar(cr, tabla):
    """Set the boxes per unit of `tabla` ({id: (n, name pattern)}).
    Returns (set, skipped) as lists of ids."""
    puestos, salteados = [], []
    for plantilla_id, (bultos, patron) in sorted(tabla.items()):
        # name is a translated jsonb: the guard matches any language
        cr.execute("""UPDATE product_template SET distri_bultos_por_unidad = %s
                       WHERE id = %s AND name::text ILIKE %s
                   RETURNING name->>'en_US'""", (bultos, plantilla_id, patron))
        fila = cr.fetchone()
        if fila:
            puestos.append(plantilla_id)
            _logger.info("product.template %s «%s»: Bultos por unidad = %s",
                         plantilla_id, fila[0], bultos)
            continue
        salteados.append(plantilla_id)
        cr.execute("SELECT name->>'en_US' FROM product_template WHERE id = %s", (plantilla_id,))
        actual = cr.fetchone()
        _logger.warning("product.template %s skipped (Bultos por unidad %s): %s",
                        plantilla_id, bultos,
                        "the name «%s» does not match %s" % (actual[0], patron)
                        if actual else "it does not exist")
    return puestos, salteados


def migrate(cr, version):
    if not version:
        return
    aplicar(cr, BULTOS_POR_UNIDAD)
