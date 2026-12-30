#!/usr/bin/env bash
# Package the Python Lambda, upload to a private S3 artifacts bucket,
# and deploy the vbst-api CloudFormation stack (DynamoDB + Lambda + HTTP API).
set -euo pipefail

STACK_NAME="${STACK_NAME:-vbst-api}"
TABLE_NAME="${TABLE_NAME:-vbst-data}"
API_NAME="${API_NAME:-vbst-api}"
GOOGLE_CLIENT_ID="${GOOGLE_CLIENT_ID:-125510728828-cd31q2lolmij04hdndj3gti994s42nrs.apps.googleusercontent.com}"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REGION="$(aws configure get region || echo us-east-1)"
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
ARTIFACT_BUCKET="${ARTIFACT_BUCKET:-vbst-deploy-artifacts-${ACCOUNT_ID}-${REGION}}"

# Ensure private S3 bucket exists for Lambda deployment zips.
if ! aws s3api head-bucket --bucket "$ARTIFACT_BUCKET" 2>/dev/null; then
  echo "Creating private artifact bucket: $ARTIFACT_BUCKET"
  if [ "$REGION" = "us-east-1" ]; then
    aws s3api create-bucket --bucket "$ARTIFACT_BUCKET" --region "$REGION" >/dev/null
  else
    aws s3api create-bucket --bucket "$ARTIFACT_BUCKET" --region "$REGION" \
      --create-bucket-configuration LocationConstraint="$REGION" >/dev/null
  fi
  aws s3api put-public-access-block --bucket "$ARTIFACT_BUCKET" \
    --public-access-block-configuration \
    "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"
fi

# Package Lambda zip.
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
ZIP_PATH="$TMP_DIR/lambda.zip"
(cd "$ROOT/backend" && zip -q "$ZIP_PATH" lambda_function.py)

HASH="$(shasum -a 256 "$ZIP_PATH" | cut -c1-12)"
S3_KEY="vbst-api/lambda-${HASH}.zip"

echo "Uploading Lambda package to s3://$ARTIFACT_BUCKET/$S3_KEY"
aws s3 cp "$ZIP_PATH" "s3://$ARTIFACT_BUCKET/$S3_KEY" --only-show-errors

echo "Deploying CloudFormation stack: $STACK_NAME ($REGION)"
aws cloudformation deploy \
  --stack-name "$STACK_NAME" \
  --template-file "$ROOT/backend/template.yaml" \
  --capabilities CAPABILITY_NAMED_IAM \
  --no-fail-on-empty-changeset \
  --parameter-overrides \
    "GoogleClientId=$GOOGLE_CLIENT_ID" \
    "TableName=$TABLE_NAME" \
    "ApiName=$API_NAME" \
    "LambdaCodeS3Bucket=$ARTIFACT_BUCKET" \
    "LambdaCodeS3Key=$S3_KEY"

echo ""
echo "Stack outputs:"
aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --query 'Stacks[0].Outputs[*].[OutputKey,OutputValue]' \
  --output table
