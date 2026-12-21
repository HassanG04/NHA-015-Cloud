"""Deploy verified code to an existing Mokhber stack without replacing databases."""
import io
import json
import re
import tarfile
from pathlib import Path
import run

ROOT=Path(__file__).resolve().parent


def archive(library):
    if not re.fullmatch(r"https://[a-z0-9]+\.cloudfront\.net",library):
        raise ValueError("Expected a CloudFront hostname")
    result=io.BytesIO()
    with tarfile.open(ROOT/"app.tar.gz") as src,tarfile.open(fileobj=result,mode="w:gz") as dest:
        for entry in src:
            value=src.extractfile(entry).read()
            if entry.name=="Streamlit/app.py":
                value=value.replace(b'os.getenv("LIBRARY_URL")',json.dumps(library).encode())
                if library.encode() not in value:
                    raise RuntimeError("Missing download link")
                entry.size=len(value)
            dest.addfile(entry,io.BytesIO(value))
    return result.getvalue()


def apply():
    p=run.params(run.stack())
    primary=p["Primary"]
    library=run.params(run.cf.describe_stacks(StackName="mokhber-downloads")["Stacks"][0])["URL"]
    if not re.fullmatch("i-[a-f0-9]+",primary):
        raise ValueError("Unknown primary")
    if "streaming|sync" not in run.command(primary,"runuser -u postgres -- psql -XAtc 'select state,sync_state from pg_stat_replication'"):
        raise RuntimeError("No synchronous standby")
    data=archive(library)
    run.s3.put_object(Bucket=run.bucket,Key="code/app.tar.gz",Body=data)
    run.s3.upload_file(str(ROOT/"recover.py"),run.bucket,"code/recover.py")
    try:
        run.s3.put_object(Bucket=run.bucket,Key="private/writer",Body=primary.encode(),IfNoneMatch="*")
    except run.errors.ClientError as error:
        if error.response["Error"]["Code"]!="PreconditionFailed":
            raise
    if run.s3.get_object(Bucket=run.bucket,Key="private/writer")["Body"].read()!=primary.encode():
        raise RuntimeError("Writer already changed, rebuild the sandbox pair")
    common=f"""set -e
cd /opt/news
aws s3 cp s3://{run.bucket}/code/app.tar.gz bundle.new --only-show-errors
"""
    db=common+f"""tar xzf bundle.new feed.py
aws s3 cp s3://{run.bucket}/code/recover.py recover.py --only-show-errors
python3 -m py_compile feed.py recover.py
mkdir -p /etc/systemd/system/postgresql.service.d
cat >/etc/systemd/system/postgresql.service.d/mokhber.conf <<'EOF'
[Service]
Restart=on-failure
RestartSec=5
Environment=BUCKET={run.bucket} PRIMARY={primary}
EOF
"""
    run.command(primary,db+f"""
BUCKET={run.bucket} PRIMARY={primary} python3 /opt/news/recover.py guard
echo 'ExecStartPre=+/usr/bin/python3 /opt/news/recover.py guard' >> /etc/systemd/system/postgresql.service.d/mokhber.conf
systemctl daemon-reload
systemctl is-active postgresql
systemctl show postgresql -p Restart
""")
    run.command(p["Standby"],db+f"""
cat >/etc/systemd/system/mokhber-recovery.service <<'EOF'
[Service]
Type=oneshot
Environment=BUCKET={run.bucket} PRIMARY={primary}
ExecStart=/usr/bin/python3 /opt/news/recover.py
EOF
cat >/etc/systemd/system/mokhber-recovery.timer <<'EOF'
[Timer]
OnActiveSec=30
OnUnitActiveSec=60
AccuracySec=5
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl start mokhber-recovery.service
systemctl enable --now mokhber-recovery.timer
systemctl is-active mokhber-recovery.timer
""")
    run.command(primary,"systemctl start news-import.service && journalctl -u news-import.service -n 5 --no-pager")
    targets=run.S.client("elbv2").describe_target_health(TargetGroupArn=p["Targets"])
    for target in targets["TargetHealthDescriptions"]:
        if target["TargetHealth"]["State"]!="healthy":
            continue
        run.command(target["Target"]["Id"],common+"""
tar xzf bundle.new Streamlit/app.py
chmod a+r Streamlit/app.py
systemctl restart mokhber
curl --retry 8 --retry-connrefused -fsS localhost:8501/_stcore/health
""")
    print("Library",library)


if __name__=="__main__":
    apply()

