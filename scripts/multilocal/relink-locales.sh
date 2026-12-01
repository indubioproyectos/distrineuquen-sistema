#!/usr/bin/env bash
# 19.0.1.129.97: links the flattened Odoo Online shops back under their
# customer (scripts/multilocal/relink_locales.py). Never touches Online.
#   scripts/multilocal/relink-locales.sh [base]      dry run (reads only)
#   CONFIRMO=1 scripts/multilocal/relink-locales.sh [base]   writes
# Default base: distri_lab, with the production snapshot (scripts/l10n_ar/lab.sh);
# needs distri_pedido 19.0.1.129.97 installed there.
set -euo pipefail
DB=${1:-distri_lab}
HERE=$(cd "$(dirname "$0")" && pwd)
NAME=distri-relink-locales-$$ \
  "$HERE/../l10n_ar/lab.sh" odoo shell -d "$DB" --no-http --log-level=warn \
  < <(echo "import os; os.environ['CONFIRMO'] = '${CONFIRMO:-0}'"; cat "$HERE/relink_locales.py")
