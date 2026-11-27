#!/usr/bin/env bash
# ONE-TIME setup: create + publish the CloudFront Function and attach it to the
# default cache behavior of the ericreinke.com distribution.
set -euo pipefail

DIST_ID="E3C4SJEM6Z34FA"
FN_NAME="ericreinke-dir-index"
HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"

echo "Creating CloudFront Function $FN_NAME..."
if aws cloudfront describe-function --name "$FN_NAME" >/dev/null 2>&1; then
  ETAG=$(aws cloudfront describe-function --name "$FN_NAME" --query ETag --output text)
  aws cloudfront update-function --name "$FN_NAME" --if-match "$ETAG" \
    --function-config Comment="Directory index + /volleyballstats redirect",Runtime=cloudfront-js-2.0 \
    --function-code "fileb://$HERE/cf-function.js" >/dev/null
else
  aws cloudfront create-function --name "$FN_NAME" \
    --function-config Comment="Directory index + /volleyballstats redirect",Runtime=cloudfront-js-2.0 \
    --function-code "fileb://$HERE/cf-function.js" >/dev/null
fi

ETAG=$(aws cloudfront describe-function --name "$FN_NAME" --query ETag --output text)
aws cloudfront publish-function --name "$FN_NAME" --if-match "$ETAG" >/dev/null
FN_ARN=$(aws cloudfront describe-function --name "$FN_NAME" --stage LIVE --query FunctionSummary.FunctionMetadata.FunctionARN --output text)
echo "Published: $FN_ARN"

echo "Attaching to default cache behavior of $DIST_ID..."
aws cloudfront get-distribution-config --id "$DIST_ID" > "$TMP/dist.json"
cp "$TMP/dist.json" "$HERE/dist-config-backup.json"   # backup of the pre-change config
DIST_ETAG=$(python3 -c "import json;print(json.load(open('$TMP/dist.json'))['ETag'])")
python3 - "$TMP/dist.json" "$TMP/new.json" "$FN_ARN" <<'PY'
import json, sys
src, dst, arn = sys.argv[1:]
cfg = json.load(open(src))["DistributionConfig"]
cfg["DefaultCacheBehavior"]["FunctionAssociations"] = {
    "Quantity": 1,
    "Items": [{"FunctionARN": arn, "EventType": "viewer-request"}],
}
json.dump(cfg, open(dst, "w"))
PY
aws cloudfront update-distribution --id "$DIST_ID" --if-match "$DIST_ETAG" \
  --distribution-config "file://$TMP/new.json" >/dev/null

echo "Done. The distribution takes a few minutes to deploy (status: InProgress -> Deployed)."
