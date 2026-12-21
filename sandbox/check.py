"""Read-only evidence by default. 'drill' briefly stops only Mokhber's writer."""
import sys
import time
import run

p = run.params(run.stack())
if not p:
    raise SystemExit("Wait for CloudFormation CREATE_COMPLETE")
autoscaling = run.S.client("autoscaling")
group = autoscaling.describe_auto_scaling_groups(AutoScalingGroupNames=[p["Group"]])["AutoScalingGroups"][0]
health=run.S.client("elbv2").describe_target_health(TargetGroupArn=p["Targets"])["TargetHealthDescriptions"]
ready={t["Target"]["Id"] for t in health if t["TargetHealth"]["State"]=="healthy"}
web = [n["InstanceId"] for n in group["Instances"] if n["LifecycleState"] == "InService" and n["InstanceId"] in ready]
print("Fleet",group["MinSize"],group["DesiredCapacity"],group["MaxSize"])
print("Healthy",len(web))
if not web:
    raise SystemExit("No healthy targets yet")
servers=web+[p["Primary"],p["Standby"]]
nodes=[i for r in run.ec.describe_instances(InstanceIds=servers)["Reservations"] for i in r["Instances"]]
for ids in (web,servers[-2:]):
    zones={n["Placement"]["AvailabilityZone"] for n in nodes if n["InstanceId"] in ids}
    print("Zones",sorted(zones))
    if len(zones)<2:
        raise SystemExit("Wait for healthy servers in two zones")
if any(n.get("PublicIpAddress") for n in nodes):
    raise SystemExit("Unexpected public IP")
print("Private addresses only")
if not all(run.s3.get_public_access_block(Bucket=run.bucket)["PublicAccessBlockConfiguration"].values()):
    raise SystemExit("S3 public access controls incomplete")
files=run.s3.list_objects_v2(Bucket=run.bucket,Prefix="raw/feeds/").get("Contents",[])
if not files:
    raise SystemExit("No RSS files yet")
print("Private snapshots",len(files),files[-1]["Key"],files[-1]["Size"],"bytes")
events=autoscaling.describe_scaling_activities(AutoScalingGroupName=p["Group"],MaxRecords=5)
for activity in events["Activities"]:
    if "alarm" in activity["Cause"].lower():
        print(activity["StatusCode"],activity["Cause"])
metrics={}
for policy in autoscaling.describe_policies(AutoScalingGroupName=p["Group"])["ScalingPolicies"]:
    target=policy["TargetTrackingConfiguration"]
    print(target["PredefinedMetricSpecification"]["PredefinedMetricType"],target["TargetValue"],
          "enabled",policy["Enabled"],"alarms",len(policy["Alarms"]))
    if policy["Enabled"] and policy["Alarms"]:
        metrics[target["PredefinedMetricSpecification"]["PredefinedMetricType"]]=target["TargetValue"]
if metrics!={"ASGAverageCPUUtilization":55,"ALBRequestCountPerTarget":25}:
    raise SystemExit("Expected both scaling policies")
query = """cd /opt/news/Streamlit
set -a
. /etc/mokhber.env
export RDS_HOST=10.20.20.10 RDS_DB=postgres RDS_USER=reader SANDBOX_HOSTS=10.20.20.10,10.20.21.10
/opt/venv/bin/python - <<'PY'
from database.connection import get_engine, detect_table
from database.queries import build_headlines_sql
from sqlalchemy import text
with get_engine().connect() as db:
    sql,_=build_headlines_sql(*detect_table())
    assert db.execute(text(sql+" LIMIT 1")).first() is not None
    print(*db.execute(text("select inet_server_addr(),pg_is_in_recovery(),id,(select count(*) from news) from proof")).one())
PY"""
run.proof()
for host in web:
    result=run.command(host,query)
    if "mokhber-replicated" not in result:
        raise SystemExit("No replicated proof row")
if sys.argv[1:]==["drill"]:
    if "10.20.20.10 False" not in result:
        raise SystemExit("Writer not verified")
    if "streaming|sync" not in run.command(p["Primary"],"""runuser -u postgres -- psql -XAtc 'select state,sync_state from pg_stat_replication'"""):
        raise SystemExit("Standby not in sync")
    try:
        run.command(p["Primary"],"set -e\nsystemd-run --on-active=90s /usr/bin/systemctl start postgresql\nsystemctl stop postgresql")
        if "10.20.21.10 True mokhber-replicated" not in run.command(web[0],query):
            raise RuntimeError("Standby read failed")
        print("READ FAILOVER VERIFIED")
    finally:
        run.command(p["Primary"],"systemctl start postgresql")
        time.sleep(6)
        run.proof()
        if "10.20.20.10 False mokhber-replicated" not in run.command(web[0],query):
            raise RuntimeError("Primary read has not recovered")
        if "streaming|sync" not in run.command(p["Primary"],"""runuser -u postgres -- psql -XAtc 'select state,sync_state from pg_stat_replication'"""):
            raise RuntimeError("Replication has not resumed")
        print("SYNCHRONOUS REPLICATION RESTORED")

