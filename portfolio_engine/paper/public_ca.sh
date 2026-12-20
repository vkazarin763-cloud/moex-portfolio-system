set -euo pipefail
bundle="$RUNNER_TEMP/portfolio-public.pem"
cp /etc/ssl/certs/ca-certificates.crt "$bundle"
for cert in Russian_Trusted_Root_CA Russian_Trusted_Sub_CA Russian_Trusted_Sub_CA_2024; do
  file="$RUNNER_TEMP/$cert.cer"
  curl -fsS --proto '=https' --retry 1 --max-time 30 "https://gu-st.ru/content/downloads/$cert.cer" -o "$file"
  openssl x509 -in "$file" -outform PEM >> "$bundle"
done
