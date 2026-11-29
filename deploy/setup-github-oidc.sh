#!/usr/bin/env bash
# ONE-TIME setup: let GitHub Actions deploy via OIDC (no long-lived AWS keys).
# Creates the GitHub OIDC provider (if missing) and a narrowly scoped IAM role that
# only the main branch of ericreinke/volleyballstattracker can assume.
set -euo pipefail

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
REPO="ericreinke/volleyballstattracker"
# GitHub's OIDC "sub" claim for this repo embeds immutable owner/repo IDs
# (owner@ownerId/repo@repoId), as observed in CloudTrail. Both formats are allowed.
REPO_IMMUTABLE="ericreinke@35472210/volleyballstattracker@1473796388"
ROLE_NAME="github-volleyballstats-deploy"
BUCKET="ericreinke.com"
PREFIX="volleyballstats"
DIST_ID="E3C4SJEM6Z34FA"
PROVIDER_ARN="arn:aws:iam::${ACCOUNT_ID}:oidc-provider/token.actions.githubusercontent.com"
TMP="$(mktemp -d)"

if ! aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$PROVIDER_ARN" >/dev/null 2>&1; then
  echo "Creating GitHub OIDC provider..."
  aws iam create-open-id-connect-provider \
    --url https://token.actions.githubusercontent.com \
    --client-id-list sts.amazonaws.com \
    --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1 >/dev/null
fi

cat > "$TMP/trust.json" <<EOF
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Federated": "${PROVIDER_ARN}" },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": [
          "repo:${REPO}:ref:refs/heads/main",
          "repo:${REPO_IMMUTABLE}:ref:refs/heads/main"
        ]
      }
    }
  }]
}
EOF

cat > "$TMP/policy.json" <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListPrefix",
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::${BUCKET}",
      "Condition": { "StringLike": { "s3:prefix": ["${PREFIX}", "${PREFIX}/*"] } }
    },
    {
      "Sid": "WritePrefix",
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:DeleteObject", "s3:GetObject"],
      "Resource": "arn:aws:s3:::${BUCKET}/${PREFIX}/*"
    },
    {
      "Sid": "Invalidate",
      "Effect": "Allow",
      "Action": "cloudfront:CreateInvalidation",
      "Resource": "arn:aws:cloudfront::${ACCOUNT_ID}:distribution/${DIST_ID}"
    }
  ]
}
EOF

if aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  aws iam update-assume-role-policy --role-name "$ROLE_NAME" --policy-document "file://$TMP/trust.json"
else
  aws iam create-role --role-name "$ROLE_NAME" \
    --description "GitHub Actions deploy for ${REPO}" \
    --assume-role-policy-document "file://$TMP/trust.json" >/dev/null
fi
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name deploy-volleyballstats \
  --policy-document "file://$TMP/policy.json"

echo "Role ready: arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}"
