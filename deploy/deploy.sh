#!/usr/bin/env bash
# Deploy bot ke Cloud Run. Pengaturan non-rahasia dibaca dari deploy/config.env (tidak di-commit).
set -euo pipefail
cd "$(dirname "$0")/.."
source deploy/config.env
PROJECT="$(gcloud config get-value project 2>/dev/null)"
SA="${SA_NAME:-bot-purchasing}@${PROJECT}.iam.gserviceaccount.com"
REGION="${REGION:-asia-southeast2}"

# kunci rahasia harus sudah berisi
for s in ANTHROPIC_API_KEY WA_TOKEN WA_APP_SECRET WA_VERIFY_TOKEN; do
  if ! gcloud secrets versions list "$s" --filter=state=enabled --format='value(name)' | grep -q .; then
    echo "BELUM: kunci $s belum diisi di Secret Manager"; exit 1
  fi
done

cat > /tmp/env.yaml <<YAML
WA_PHONE_NUMBER_ID: "${WA_PHONE_NUMBER_ID}"
OWNER_NUMBER: "${OWNER_NUMBER}"
TEAM_NUMBERS: "${TEAM_NUMBERS:-}"
MASTER_SHEET_ID: "${MASTER_SHEET_ID}"
PROJECTS_JSON: '${PROJECTS_JSON}'
APPROVAL_TEMPLATE: "${APPROVAL_TEMPLATE:-}"
SUPPLIER_NUMBERS: "${SUPPLIER_NUMBERS:-}"
FINANCE_NUMBERS: "${FINANCE_NUMBERS:-}"
RECEIVER_NUMBERS: "${RECEIVER_NUMBERS:-}"
RFQ_TEMPLATE: "${RFQ_TEMPLATE:-}"
AUTO_APPROVE_MAX: "${AUTO_APPROVE_MAX:-2000000}"
AUTO_APPROVE_HOURS: "${AUTO_APPROVE_HOURS:-4}"
AUTO_APPROVE_DAILY: "${AUTO_APPROVE_DAILY:-5000000}"
REMIND_APPROVAL_HOURS: "${REMIND_APPROVAL_HOURS:-2}"
REMIND_NOTA_DAYS: "${REMIND_NOTA_DAYS:-3}"
TZ_NAME: "Asia/Jakarta"
DB_PATH: "/tmp/agent.db"
YAML

gcloud run deploy purchasing-agent --source . --region "$REGION" \
  --service-account "$SA" --allow-unauthenticated \
  --no-cpu-throttling --min-instances 1 --max-instances 1 \
  --env-vars-file /tmp/env.yaml \
  --set-secrets ANTHROPIC_API_KEY=ANTHROPIC_API_KEY:latest,WA_TOKEN=WA_TOKEN:latest,WA_APP_SECRET=WA_APP_SECRET:latest,WA_VERIFY_TOKEN=WA_VERIFY_TOKEN:latest
URL="$(gcloud run services describe purchasing-agent --region "$REGION" --format='value(status.url)')"
echo "Callback URL untuk Meta: ${URL}/webhook"
echo "DEPLOY_OK"
