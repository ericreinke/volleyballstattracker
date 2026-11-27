#!/usr/bin/env bash
# Upload the app to s3://ericreinke.com/volleyballstats/ and invalidate CloudFront.
# Re-run this every time you change the app.
set -euo pipefail

BUCKET="ericreinke.com"
PREFIX="volleyballstats"
DIST_ID="E3C4SJEM6Z34FA"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

# Vendored libraries rarely change: cache for a day.
aws s3 sync "$ROOT/vendor" "s3://$BUCKET/$PREFIX/vendor" --delete \
  --cache-control "public, max-age=86400"

# index.html: always revalidate so new versions show up immediately.
aws s3 cp "$ROOT/index.html" "s3://$BUCKET/$PREFIX/index.html" \
  --content-type "text/html; charset=utf-8" --cache-control "no-cache"

aws cloudfront create-invalidation --distribution-id "$DIST_ID" \
  --paths "/$PREFIX" "/$PREFIX/*" --query Invalidation.Id --output text

echo "Deployed: https://ericreinke.com/$PREFIX/"
