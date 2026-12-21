set -Eeuo pipefail
umask 077
export AWS_DEFAULT_REGION=us-east-1
role=ROLE_PLACEHOLDER
retry() {
  for n in $(seq 1 20); do
    if "$@"; then return 0; fi
    sleep 6
  done
  return 1
}
host=$(hostname)
report() {
  printf '%s\n' "$1" | aws s3 cp - "s3://$BUCKET/status/$role-$host" --only-show-errors || true
}
trap 'report "failed at line $LINENO"' ERR
report starting
mkdir -p /opt/news
cd /opt/news
retry aws s3 cp "s3://$BUCKET/code/app.tar.gz" app.tar.gz --only-show-errors
tar -xzf app.tar.gz
retry aws s3 cp "s3://$BUCKET/private/reader" /root/readpw --only-show-errors
readpw=$(cat /root/readpw)
if [ "$role" = web ]; then
  report dependencies
  retry dnf install -y python3.11 python3.11-pip
  python3.11 -m venv /opt/venv
  retry /opt/venv/bin/pip install --only-binary=:all: -r Streamlit/requirements.txt
  useradd --system --create-home mokhber
  chmod -R a+rX /opt/news /opt/venv
  printf 'RDS_PASSWORD=%s\n' "$readpw" >/etc/mokhber.env
  cat >/etc/systemd/system/mokhber.service <<'UNIT'
[Unit]
After=network-online.target
[Service]
User=mokhber
WorkingDirectory=/opt/news/Streamlit
EnvironmentFile=/etc/mokhber.env
Environment=RDS_DB=postgres RDS_USER=reader RDS_HOST=10.20.20.10 SANDBOX_HOSTS=10.20.20.10,10.20.21.10
ExecStart=/opt/venv/bin/streamlit run app.py --server.address=0.0.0.0 --server.port=8501 --server.headless=true --browser.gatherUsageStats=false
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable --now mokhber
  retry curl -fsS localhost:8501/_stcore/health
  report serving
  exit 0
fi
report database
retry dnf install -y postgresql15-server postgresql15 openssl
retry aws s3 cp "s3://$BUCKET/private/replica" /root/replpw --only-show-errors
pw=$(cat /root/replpw)
pg=/var/lib/pgsql/data
psql_local() { runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -d postgres "$@"; }
cd /var/lib/pgsql
if [ "$role" = primary ]; then
  postgresql-setup --initdb
  openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=mokhber -keyout "$pg/server.key" -out "$pg/server.crt"
  chown postgres:postgres "$pg"/server.{key,crt}
  chmod 600 "$pg/server.key"
  cat >>"$pg/postgresql.conf" <<'CONF'
listen_addresses='*'
ssl=on
password_encryption='scram-sha-256'
wal_level=replica
wal_keep_size='256MB'
hot_standby=on
synchronous_commit=remote_apply
CONF
  cat >>"$pg/pg_hba.conf" <<'HBA'
hostssl replication replicator 10.20.21.10/32 scram-sha-256
hostssl postgres reader 10.20.10.0/23 scram-sha-256
HBA
  systemctl enable --now postgresql
  psql_local <<SQL
CREATE ROLE reader LOGIN PASSWORD '$readpw';
CREATE ROLE replicator REPLICATION LOGIN PASSWORD '$pw';
CREATE TABLE news(id serial PRIMARY KEY,source text,language text,category text,title text,url text UNIQUE,summary text,image_url text,published_date text,scraped_at text,sentiment text,inserted_at timestamptz DEFAULT now());
GRANT SELECT ON news TO reader;
CREATE TABLE proof(id text PRIMARY KEY,created timestamptz DEFAULT now());
GRANT SELECT ON proof TO reader;
SQL
  report waiting-for-standby
  for n in $(seq 1 120); do
    if [ "$(psql_local -Atc "SELECT count(*) FROM pg_stat_replication WHERE state='streaming'")" = 1 ]; then break; fi
    sleep 5
  done
  echo "synchronous_standby_names='*'" >> "$pg/postgresql.conf"
  psql_local -c 'SELECT pg_reload_conf()'
  sleep 2
  timeout 120 runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -c "INSERT INTO proof VALUES ('mokhber-replicated')"
  report synchronous
else
  report waiting-for-primary
  install -d -o postgres -g postgres -m 700 "$pg"
  printf '10.20.20.10:5432:replication:replicator:%s\n' "$pw" > /var/lib/pgsql/.pgpass
  chown postgres:postgres /var/lib/pgsql/.pgpass
  chmod 600 /var/lib/pgsql/.pgpass
  for n in $(seq 1 100); do
    if runuser -u postgres -- pg_basebackup -d 'host=10.20.20.10 user=replicator sslmode=require connect_timeout=3' -w -D "$pg" -R -X stream; then break; fi
    sleep 5
  done
  test -f "$pg/standby.signal"
  systemctl enable --now postgresql
  for n in $(seq 1 90); do
    if [ "$(psql_local -Atc "SELECT count(*) FROM proof WHERE id='mokhber-replicated'")" = 1 ]; then break; fi
    sleep 5
  done
  test "$(psql_local -Atc "SELECT count(*) FROM proof")" = 1
  report replicated
fi
cat >/etc/systemd/system/news-import.service <<UNIT
[Service]
Type=oneshot
Environment=BUCKET=$BUCKET AWS_DEFAULT_REGION=us-east-1
ExecStart=/usr/bin/python3 /opt/news/feed.py
UNIT
cat >/etc/systemd/system/news-import.timer <<'UNIT'
[Timer]
OnActiveSec=10s
OnUnitActiveSec=15min
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now news-import.timer

