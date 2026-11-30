#!/usr/bin/env bash
# Daftarkan webhook bot di aplikasi Meta dan sambungkan akun WhatsApp Business ke aplikasi.
# Rahasia diambil dari Secret Manager dan tidak ditampilkan.
# Pakai: bash deploy/webhook.sh <APP_ID> <WABA_ID>
set -euo pipefail
cd "$(dirname "$0")/.."
source deploy/config.env
APP_ID="${1:?APP_ID}"; WABA_ID="${2:?WABA_ID}"
G=https://graph.facebook.com/v21.0
URL=$(gcloud run services describe purchasing-agent --region asia-southeast2 --format='value(status.url)')
S=$(gcloud secrets versions access latest --secret=WA_APP_SECRET)
V=$(gcloud secrets versions access latest --secret=WA_VERIFY_TOKEN)
T=$(gcloud secrets versions access latest --secret=WA_TOKEN)
echo "Webhook aplikasi:"
curl -s -X POST "$G/$APP_ID/subscriptions" \
  --data-urlencode "object=whatsapp_business_account" \
  --data-urlencode "callback_url=$URL/webhook" \
  --data-urlencode "verify_token=$V" \
  --data-urlencode "fields=messages" \
  --data-urlencode "access_token=$APP_ID|$S"; echo
echo "Akun WhatsApp Business ke aplikasi:"
curl -s -X POST -H "Authorization: Bearer $T" "$G/$WABA_ID/subscribed_apps"; echo
echo "Cek:"
curl -s -G "$G/$APP_ID/subscriptions" --data-urlencode "access_token=$APP_ID|$S" \
  | grep -o '"callback_url":"[^"]*"\|"active":[a-z]*\|"name":"messages"' || true
echo WEBHOOK_OK
