#!/usr/bin/env bash
set -euo pipefail

echo "Bootstrapping MediLink LocalStack S3 & KMS in ap-south-1..."

awslocal s3api create-bucket \
  --bucket "${AWS_S3_BUCKET:-medilink-reports-ap-south-1}" \
  --region "${AWS_REGION:-ap-south-1}" \
  --create-bucket-configuration LocationConstraint="${AWS_REGION:-ap-south-1}" || true

KEY_ID=$(awslocal kms create-key \
  --region "${AWS_REGION:-ap-south-1}" \
  --description "MediLink Envelope Wrapping Key (India ap-south-1)" \
  --query 'KeyMetadata.KeyId' \
  --output text)

awslocal kms create-alias \
  --region "${AWS_REGION:-ap-south-1}" \
  --alias-name "${AWS_KMS_KEY_ID:-alias/medilink-reports-dev}" \
  --target-key-id "${KEY_ID}" || true

echo "LocalStack S3 & KMS initialized cleanly in ap-south-1."
