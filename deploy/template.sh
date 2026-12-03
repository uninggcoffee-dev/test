#!/usr/bin/env bash
# Buat template WhatsApp "tanya_harga" (pesan pertama bot ke supplier) lewat API Meta.
# Token diambil dari Secret Manager dan tidak ditampilkan. Pakai: bash deploy/template.sh <WABA_ID>
set -euo pipefail
WABA_ID="${1:?WABA_ID}"
T=$(gcloud secrets versions access latest --secret=WA_TOKEN)
G=https://graph.facebook.com/v21.0
BODY='Halo {{1}}, kami dari tim purchasing proyek {{2}} ingin menanyakan harga untuk: {{3}}. Dikirim ke {{4}}, dibutuhkan {{5}}. Mohon info harga satuan, ongkos kirim, waktu kirim, dan cara bayar. Terima kasih.'
cat > /tmp/tpl.json <<JSON
{"name":"tanya_harga","language":"id","category":"UTILITY",
 "components":[{"type":"BODY","text":"$BODY",
  "example":{"body_text":[["Toko Bangunan Sejahtera","Polewali Mandar","Semen 50 kg 20 sak; Besi ulir 10 mm 50 batang","lokasi proyek","2026-12-05"]]}}]}
JSON
curl -s -X POST -H "Authorization: Bearer $T" -H "Content-Type: application/json" \
  --data @/tmp/tpl.json "$G/$WABA_ID/message_templates"; echo
echo "Status template:"
curl -s -G -H "Authorization: Bearer $T" "$G/$WABA_ID/message_templates" \
  --data-urlencode "name=tanya_harga" --data-urlencode "fields=name,status,category,rejected_reason"; echo
unset T
