#!/usr/bin/env bash
# Stage the site on the PREVIEW Pages project (kaliabe-flare-preview.pages.dev).
# Never touches kaliabe-flare-web / flaretracker.kaliabe.ng.
#
# Builds a throwaway copy of web/ so the noindex header and meta tag exist only
# in the preview upload, never in the repo (a merge must not noindex production).
set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT=kaliabe-flare-preview
python3 scripts/build_provenance.py

STAGE="$(mktemp -d "${TMPDIR:-/tmp}/flare-preview.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
cp -r web/public web/functions "$STAGE/"
STAMP="$(date +%s)"
python3 - "$STAGE/public" "$STAMP" <<'PY'
import hashlib, pathlib, re, sys
pub, stamp = pathlib.Path(sys.argv[1]), sys.argv[2]
assets = sorted(pub.glob('js/*.js')) + sorted(pub.glob('css/*.css'))
for page in pub.rglob('*.html'):
    s = page.read_text(encoding='utf-8')
    for a in assets:
        rel = a.relative_to(pub).as_posix()
        h = hashlib.md5(a.read_bytes()).hexdigest()[:8]
        s = re.sub(rf'(src|href)="\./{re.escape(rel)}(?:\?v=[^"]*)?"', rf'\1="./{rel}?v={h}.{stamp}"', s)
    s = s.replace('<meta charset="UTF-8" />', '<meta charset="UTF-8" />\n<meta name="robots" content="noindex, nofollow" />', 1)
    page.write_text(s, encoding='utf-8')
hdr = pub / '_headers'
# Pages applies one rule per identical pattern, so add the tag inside the existing /* block.
h = hdr.read_text(encoding='utf-8')
h = h.replace('/*\n', '/*\n  X-Robots-Tag: noindex, nofollow\n', 1) if h.startswith('/*\n') else '/*\n  X-Robots-Tag: noindex, nofollow\n\n' + h
hdr.write_text(h, encoding='utf-8')
PY
printf 'User-agent: *\nDisallow: /\n' > "$STAGE/public/robots.txt"

npx wrangler pages project list 2>/dev/null | grep -q " $PROJECT " \
  || npx wrangler pages project create "$PROJECT" --production-branch=main
( cd "$STAGE" && npx wrangler pages deploy public --project-name="$PROJECT" --branch=main \
    --commit-hash="$(git -C "$OLDPWD" rev-parse HEAD)" --commit-message="preview $(git -C "$OLDPWD" rev-parse --short HEAD)" --commit-dirty=true 2>&1 | tail -4 )
echo "preview: https://$PROJECT.pages.dev/"
