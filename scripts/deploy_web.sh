#!/usr/bin/env bash
# Deploy the Kaliabe Flare Tracker web layer.
#
# Why this exists: scripts were loaded without a version query, so a deploy
# left the custom domain serving the PREVIOUS app.js out of the edge cache for
# its full TTL, while index.html (max-age=0) updated immediately. The result was
# a page whose HTML promised a feature its JavaScript did not have. A content
# hash alone is not enough either: a URL fetched by hand before it is deployed
# gets cached with the old body and stays poisoned. So the stamp carries the
# content hash AND the deploy epoch, which is fresh by construction, and the
# script reads the alias back afterwards to prove what landed.
set -euo pipefail
cd "$(dirname "$0")/.."

STAMP="$(date +%s)"
python3 - "$STAMP" <<'PY'
import hashlib, re, sys, pathlib
stamp = sys.argv[1]
for idx in [pathlib.Path("web/public/ledger.html"), pathlib.Path("web/public/index.html")]:
  s = idx.read_text(encoding="utf-8")
  for asset in sorted(pathlib.Path("web/public/js").glob("*.js")) + sorted(pathlib.Path("web/public/css").glob("*.css")):
    h = hashlib.md5(asset.read_bytes()).hexdigest()[:8]
    rel = asset.relative_to("web/public").as_posix()
    base = re.escape(rel)
    pattern = rf'(src|href)="\./{base}(?:\?v=[^"]*)?"'
    s, n = re.subn(pattern, rf'\1="./{rel}?v={h}.{stamp}"', s)
    if n:
        print(f"  {idx.name}: {rel:22s} -> ?v={h}.{stamp}")
  idx.write_text(s, encoding="utf-8")
PY

echo "  deploying..."
( cd web && npx wrangler pages deploy public \
    --project-name=kaliabe-flare-web --branch=main --commit-dirty=true 2>&1 | tail -3 )

echo "  verifying the alias serves the stamped files..."
fail=0
for f in js/app.js js/decision.js js/atlas.js css/base.css; do
  [ -f "web/public/$f" ] || continue
  want=$(grep -oE "\./$f\?v=[^\"]*" web/public/ledger.html | head -1 | sed 's/.*?v=//')
  [ -n "$want" ] || continue
  got=$(curl -s "https://flaretracker.kaliabe.ng/$f?v=$want" | wc -c)
  exp=$(wc -c < "web/public/$f")
  if [ "$got" = "$exp" ]; then
    echo "  ok   $f?v=$want  ($got bytes)"
  else
    echo "  STALE $f?v=$want  live=$got expected=$exp"
    fail=1
  fi
done
grep -q 'id="siteFilter"' <(curl -s https://flaretracker.kaliabe.ng/ledger.html) \
  && echo "  ok   search input present on the live page" \
  || { echo "  MISSING search input on the live page"; fail=1; }

exit $fail
