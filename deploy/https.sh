#!/usr/bin/env bash
# Dedicated Ubuntu 24.04 host only. Run as root with a public IPv4 and ACME contact email.
set -euo pipefail
ip=${1:?Elastic IP required}
email=${2:?Email required}
python3 -c 'import sys,ipaddress; assert ipaddress.IPv4Address(sys.argv[1]).is_global' "$ip"
install -d /var/www/acme
if [[ ! -x /opt/claimiq-cert/bin/certbot ]]; then
  python3 -m venv /opt/claimiq-cert
  /opt/claimiq-cert/bin/pip install 'certbot>=5.4,<7'
fi
certbot=/opt/claimiq-cert/bin/certbot
site=/etc/nginx/sites-available/claimiq
if [[ ! -e "$site" ]]; then
  cat > "$site" <<'NGINX'
server {
 listen 80 default_server;
 server_name _;
 access_log off;
 location ^~ /.well-known/acme-challenge/ { root /var/www/acme; }
 location / { return 404; }
}
NGINX
fi
rm -f /etc/nginx/sites-enabled/default
ln -sfn "$site" /etc/nginx/sites-enabled/claimiq
nginx -t
systemctl enable --now nginx
systemctl reload nginx
"$certbot" certonly --non-interactive --agree-tos --email "$email" --cert-name claimiq \
  --preferred-profile shortlived --webroot -w /var/www/acme --ip-address "$ip" --keep-until-expiring
cat > "$site" <<'NGINX'
limit_req_zone $binary_remote_addr zone=desk:10m rate=10r/s;
limit_req_zone $binary_remote_addr zone=claims:10m rate=5r/s;
server {
 listen 80 default_server;
 server_name _;
 access_log off;
 location ^~ /.well-known/acme-challenge/ { root /var/www/acme; }
 location / { return 308 https://HOST_IP$request_uri; }
}
server {
 listen 443 ssl default_server;
 server_name HOST_IP;
 if ($host != HOST_IP) { return 404; }
 ssl_certificate /etc/letsencrypt/live/claimiq/fullchain.pem;
 ssl_certificate_key /etc/letsencrypt/live/claimiq/privkey.pem;
 ssl_protocols TLSv1.2 TLSv1.3;
 access_log off;
 add_header Referrer-Policy no-referrer always;
 add_header Permissions-Policy "camera=(), microphone=(), geolocation=()" always;
 limit_req_status 429;
 proxy_set_header Host $host;
 proxy_set_header X-Forwarded-Proto https;
 proxy_read_timeout 135s;
 proxy_buffering off;
 proxy_request_buffering off;
 proxy_http_version 1.1;
 location ~ ^/desk(/|$) {
   limit_req zone=desk burst=25 nodelay;
   client_max_body_size 115m;
   proxy_pass http://127.0.0.1:8080;
 }
 location ~ ^/api/eval/claims(/status/[0-9a-fA-F-]+)?$ {
   limit_req zone=claims burst=20 nodelay;
   client_max_body_size 512k;
   proxy_pass http://127.0.0.1:8080;
 }
 location ~ ^/(index\.html|claimiq\.svg|assets/[a-zA-Z0-9_.-]+)?$ {
   limit_except GET { deny all; }
   proxy_pass http://127.0.0.1:8080;
 }
 location / { return 404; }
}
NGINX
sed -i "s/HOST_IP/$ip/g" "$site"
nginx -t
systemctl reload nginx
cat >/etc/systemd/system/claimiq-renew.service <<'UNIT'
[Unit]
Description=Renew ClaimIQ short-lived certificate
After=network-online.target
[Service]
Type=oneshot
ExecStart=/opt/claimiq-cert/bin/certbot renew --cert-name claimiq --quiet --deploy-hook "systemctl reload nginx"
UNIT
cat >/etc/systemd/system/claimiq-renew.timer <<'UNIT'
[Unit]
Description=Check ClaimIQ certificate twice a day
[Timer]
OnCalendar=*-*-* 00,12:00:00
RandomizedDelaySec=1800
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now claimiq-renew.timer
curl --fail --silent --show-error --resolve "$ip:443:127.0.0.1" "https://$ip/" >/dev/null
