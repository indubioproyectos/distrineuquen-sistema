"""One rule for amounts typed by people (19.0.1.129.108, review finding H-19).

The same text used to mean different money on different screens: «25,000»
was $ 25.000 in the driver app but $ 25 on /cobro, /deposito and the caja.
This module is THE parser for typed money on the server; its JavaScript twin
is static/src/kit/montos.js (window.DNMonto), with the same rules and the
same test table (tests/test_v129_108_montos.py).

The rule (Argentine convention: «.» groups thousands, «,» marks cents):

    "$", spaces and a leading "-" are allowed; nothing else but digits,
    "." and ",".

    With a comma (only one):
      - 1 or 2 digits after it: cents. Before it, plain digits or groups of
        thousands with dots:  "25000,5" -> 25000.5, "25.000,50" -> 25000.5
      - exactly 3 digits after it and no dot before it: AMBIGUOUS. «25,000»
        may be $ 25.000 (comma typed as the thousands mark, English style)
        or $ 25 (comma as decimal, three decimals). It is never guessed:
        the screen asks «¿Quisiste decir $ 25.000 o $ 25?» and the server
        refuses it (an old cached page cannot slip it through).
      - anything else ("1.250,000", "1,5,0", "25,", ",5"): invalid.
    Without a comma:
      - plain digits: "25000" -> 25000
      - dots grouping thousands: "25.000" -> 25000, "1.500" -> 1500. Not
        ambiguous: in Argentina a dot followed by three digits is always the
        thousands mark.
      - one dot with 1 or 2 digits after four or more digits: a decimal dot
        (a PC numeric keypad): "1500.5" -> 1500.5
      - anything else ("1.5", "12.50", "1.50.0"): invalid, as since
        19.0.1.93.0 (C12): «1.5» may be a typo of 1.500.

The result is rounded to cents. Empty text is None; the callers decide
whether zero, negatives or empty are acceptable.
"""
import re

THOUSANDS = re.compile(r"\d{1,3}(?:\.\d{3})+")
DIGITS = re.compile(r"\d+")
DOT_DECIMAL = re.compile(r"(\d{4,})\.(\d{1,2})")
STRIP = re.compile(r"[\s  $]")

AMBIGUO = "¿Quisiste decir %s o %s? Escribí %s o %s (la coma es solo para los centavos)."
INVALIDO = ("No se entiende el importe «%s»: escribí 1500 (o 1.500) para mil quinientos, y "
            "usá la coma para los centavos (1500,50).")


class MontoInvalido(ValueError):
    """Text that is not an amount under the rule."""

    def __init__(self, typed):
        super().__init__(INVALIDO % typed)
        self.typed = typed


class MontoAmbiguo(ValueError):
    """«25,000»: two readings; `opciones` = (thousands reading, decimal reading)."""

    def __init__(self, typed, opciones):
        super().__init__(texto_ambiguo(opciones))
        self.typed = typed
        self.opciones = opciones


def _entero(parte):
    """The integer part before a comma: plain digits or dotted thousands."""
    if DIGITS.fullmatch(parte):
        return int(parte)
    if THOUSANDS.fullmatch(parte):
        return int(parte.replace(".", ""))
    return None


def parse_monto(value):
    """Typed text -> float rounded to cents, or None when empty. Numbers
    (int/float, not bool) pass through rounded. Raises MontoAmbiguo or
    MontoInvalido (both ValueError)."""
    if value is None or value is False:
        return None
    if isinstance(value, bool):
        raise MontoInvalido(str(value))
    if isinstance(value, (int, float)):
        if value != value or value in (float("inf"), float("-inf")):
            raise MontoInvalido(str(value))
        return round(float(value), 2)
    typed = str(value).strip()
    text = STRIP.sub("", typed)
    if not text:
        return None
    signo = 1
    if text.startswith("-"):
        signo, text = -1, text[1:]
    if not text or not re.fullmatch(r"[\d.,]+", text):
        raise MontoInvalido(typed)
    if "," in text:
        if text.count(",") > 1:
            raise MontoInvalido(typed)
        antes, despues = text.split(",")
        entero = _entero(antes)
        if entero is None or not DIGITS.fullmatch(despues) or len(despues) > 3:
            raise MontoInvalido(typed)
        if len(despues) == 3:
            if "." in antes:
                raise MontoInvalido(typed)
            miles = signo * float(entero * 1000 + int(despues))
            # the decimal reading in cents, as it would be stored
            decimal = signo * round(entero + int(despues) / 1000.0, 2)
            raise MontoAmbiguo(typed, (miles, decimal))
        return round(signo * (entero + int(despues) / (10.0 ** len(despues))), 2)
    if DIGITS.fullmatch(text):
        return float(signo * int(text))
    if THOUSANDS.fullmatch(text):
        return float(signo * int(text.replace(".", "")))
    match = DOT_DECIMAL.fullmatch(text)
    if match:
        return round(signo * float(text), 2)
    raise MontoInvalido(typed)


def formato_numero(value):
    """es-AR digits without the money sign: 25000 -> "25.000",
    25000.5 -> "25.000,50", 1.5 -> "1,50" (cents only when there are any)."""
    value = round(float(value), 2)
    decimales = 0 if value == int(value) else 2
    texto = "{:,.{n}f}".format(abs(value), n=decimales)
    texto = texto.replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if value < 0 else "") + texto


def formato_monto(value):
    """«$ 25.000», «$ 25.000,50»."""
    return "$ " + formato_numero(value)


def texto_ambiguo(opciones):
    """«¿Quisiste decir $ 25.000 o $ 25? ...»"""
    miles, decimal = opciones
    return AMBIGUO % (formato_monto(miles), formato_monto(decimal),
                      formato_numero(miles).replace(".", ""), formato_numero(decimal))
