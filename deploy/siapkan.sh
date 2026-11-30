#!/usr/bin/env bash
# Siapkan project Google Cloud untuk bot WhatsApp (dijalankan sekali di Cloud Shell).
# Tidak berisi data rahasia: kunci API dan token diisi pemilik sendiri lewat Secret Manager.
set -euo pipefail
PROJECT="$(gcloud config get-value project 2>/dev/null)"
SA_NAME="${SA_NAME:-bot-purchasing}"
SA="${SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"

echo "== Aktifkan layanan"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com sheets.googleapis.com drive.googleapis.com

echo "== Izin build untuk Cloud Run (deploy dari source)"
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role=roles/run.builder --condition=None -q >/dev/null

echo "== Tempat kunci rahasia (isinya ditempel pemilik di Secret Manager)"
for s in ANTHROPIC_API_KEY WA_TOKEN WA_APP_SECRET; do
  gcloud secrets describe "$s" >/dev/null 2>&1 || gcloud secrets create "$s" --replication-policy=automatic -q
done
if ! gcloud secrets describe WA_VERIFY_TOKEN >/dev/null 2>&1; then
  # kata verifikasi webhook dibuat acak di sini, tidak pernah ditampilkan
  openssl rand -hex 24 | tr -d '\n' | gcloud secrets create WA_VERIFY_TOKEN --replication-policy=automatic --data-file=- -q
fi
for s in ANTHROPIC_API_KEY WA_TOKEN WA_APP_SECRET WA_VERIFY_TOKEN; do
  gcloud secrets add-iam-policy-binding "$s" --member="serviceAccount:$SA" \
    --role=roles/secretmanager.secretAccessor -q >/dev/null
done
gcloud secrets list --format='table(name,createTime)'
echo "SIAP_OK"
