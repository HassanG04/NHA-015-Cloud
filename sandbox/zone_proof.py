"""Controlled zone isolation and automatic promotion proof. Only for zone_trial.py."""
import json
import sys
import time
from pathlib import Path
import run
from zone_trial import NAME, A, B, log
from smoke import probe

run.name = NAME
run.bucket = NAME + "-" + run.account
ec = run.ec
elb = run.S.client("elbv2")
stack = run.stack()
if stack["StackName"] != NAME or stack["StackStatus"] != "CREATE_COMPLETE":
    raise RuntimeError("Require complete test stack")
resources = {r["LogicalResourceId"]:r["PhysicalResourceId"] for r in
             run.cf.list_stack_resources(StackName=stack["StackId"])["StackResourceSummaries"]}
p = run.params(stack)
a, b, w = resources["PostgresA"], resources["PostgresB"], resources["TrialWeb"]
affected = [resources[k] for k in ("PublicA","PrivateA","DataA")]
deny = resources["Isolation"]
statefile = Path("original-acls.json")
web = probe.replace("ALB_ADDRESS",p["URL"].replace("http://","ws://"))


def states():
    rows = {i["InstanceId"]:i for r in ec.describe_instances(InstanceIds=[a,b,w])["Reservations"]
            for i in r["Instances"]}
    for host, ip, subnet, zone in [(a,A,"DataA","a"),(w,"10.20.30.10","PrivateA","a"),(b,B,"DataB","b")]:
        r = rows[host]
        if (r["PrivateIpAddress"],r["SubnetId"],r["Placement"]["AvailabilityZone"]) != (
                ip, resources[subnet], "us-east-1"+zone) or r.get("PublicIpAddress"):
            raise RuntimeError("Unexpected instance scope")
    return [rows[h]["State"]["Name"] for h in (a,w,b)]


def association(subnet):
    if subnet not in affected:
        raise RuntimeError("Unexpected subnet")
    items = ec.describe_network_acls(Filters=[{"Name":"association.subnet-id","Values":[subnet]}])["NetworkAcls"]
    item, = items
    return item["NetworkAclId"], next(v["NetworkAclAssociationId"] for v in item["Associations"] if v["SubnetId"]==subnet)


def restore():
    saved = json.loads(statefile.read_text())
    if set(saved)!=set(affected):
        raise RuntimeError("Wrong stack")
    for subnet in reversed(affected):
        current, assoc = association(subnet)
        if current == deny:
            ec.replace_network_acl_association(AssociationId=assoc,NetworkAclId=saved[subnet])
    for _ in range(12):
        if all(association(s)[0]==saved[s] for s in affected):
            log("RESTORED 3/3 original subnet ACLs")
            return
        time.sleep(2)
    raise RuntimeError("Check test subnet ACLs")


def targets():
    return {r["Target"]["Id"]:r["TargetHealth"]["State"] for r in
            elb.describe_target_health(TargetGroupArn=p["Targets"])["TargetHealthDescriptions"]}


def sql(host, statement):
    import shlex
    return run.command(host,"cd /var/lib/pgsql && timeout 15 runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -c "+shlex.quote(statement))


def owner():
    return run.s3.get_object(Bucket=run.bucket,Key="private/writer")["Body"].read().decode().strip()


def dry(fn,**kwargs):
    try:
        fn(DryRun=True,**kwargs)
    except run.errors.ClientError as e:
        if e.response["Error"]["Code"]=="DryRunOperation":
            return
        raise RuntimeError(e.response["Error"]["Code"]) from None
    raise RuntimeError("Unexpected dry run response")


def preflight():
    if states()!=["running"]*3 or targets()!={w:"healthy",b:"healthy"} or owner()!=a:
        raise RuntimeError("Test pair or web targets not ready")
    if any(x["RuleAction"]!="deny" for x in ec.describe_network_acls(NetworkAclIds=[deny])["NetworkAcls"][0]["Entries"]):
        raise RuntimeError("Unexpected ACL")
    for subnet in affected:
        current, assoc = association(subnet)
        if current==deny:
            raise RuntimeError("Already isolated")
        dry(ec.replace_network_acl_association,AssociationId=assoc,NetworkAclId=deny)
    dry(ec.stop_instances,InstanceIds=[a,w])
    run.command(b,"systemctl is-active mokhber-recovery.timer && systemctl is-active postgresql")
    if sql(a,"select state,sync_state from pg_stat_replication")!="streaming|sync":
        raise RuntimeError("Replication not synchronous")
    if sql(b,"select pg_is_in_recovery()")!="t":
        raise RuntimeError("No standby")
    run.command(b,web)
    log("BASELINE two healthy targets, streaming|sync, timer active, stop and ACL dry runs passed")


def proof():
    log("STATE writer A, web A, survivor B",states())
    if states()!=["stopped","stopped","running"] or owner()!="standby":
        raise RuntimeError("Promotion not verified")
    if sql(b,"select pg_is_in_recovery(),current_setting('transaction_read_only'),(select count(*) from news)")[:6]!="f|off|":
        raise RuntimeError("Survivor not writable")
    run.command(b,"journalctl -u mokhber-recovery.service --no-pager -o short-iso -n 18 | grep -E 'promoted|already writer|no verified stop' | tail -4")
    if sql(b,"select count(*) from proof where id in ('mokhber-replicated','trial-before')")!="2":
        raise RuntimeError("Missing pre-failure records")
    sql(b,"INSERT INTO proof(id) VALUES ('trial-after') ON CONFLICT DO NOTHING")
    if sql(b,"select id from proof where id like 'trial-%' order by id")!="trial-after\ntrial-before":
        raise RuntimeError("Write readback failed")
    log("COMMITTED on B, both markers verified in a new session")
    run.command(b,"journalctl -u news-import.service --no-pager -o short-iso -n 6")
    log("ALB A and B",targets().get(w),targets().get(b))
    if targets().get(b)!="healthy" or targets().get(w)=="healthy":
        raise RuntimeError("Unexpected health")
    for n in range(3):
        try:
            run.command(b,web)
            log("FRESH DASHBOARD via drill ALB on attempt",n+1)
            break
        except RuntimeError:
            log("Dashboard attempt failed",n+1)
    else:
        raise RuntimeError("No dashboard session")
    log("ISOLATION at final check",sum(association(s)[0]==deny for s in affected),"/3",states())


def drill():
    preflight()
    if statefile.exists():
        raise RuntimeError("One use per trial")
    saved = {subnet:association(subnet)[0] for subnet in affected}
    statefile.write_text(json.dumps(saved))
    sql(a,"INSERT INTO proof(id) VALUES ('trial-before')")
    if sql(b,"select id from proof where id='trial-before'")!="trial-before":
        raise RuntimeError("Missing baseline")
    log("BEFORE marker replicated")
    try:
        for subnet in affected:
            old, assoc = association(subnet)
            if old!=saved[subnet]:
                raise RuntimeError("ACL changed")
            ec.replace_network_acl_association(AssociationId=assoc,NetworkAclId=deny)
        time.sleep(3)
        if not all(association(s)[0]==deny for s in affected):
            raise RuntimeError("Incomplete isolation")
        log("ISOLATED 3/3 trial subnets us-east-1a, stopping both EC2 instances")
        ec.stop_instances(InstanceIds=[a,w])
        for _ in range(45):
            status = states()
            health = targets()
            moved = owner()=="standby"
            log("OBSERVED",*status,"targets",health.get(w),health.get(b),"ownership moved",moved)
            if moved and status==["stopped","stopped","running"] and health.get(w)!="healthy":
                time.sleep(7)
                proof()
                return
            time.sleep(5)
        run.command(b,"journalctl -u mokhber-recovery.service -n 8 --no-pager")
        raise RuntimeError("No automatic promotion observed")
    finally:
        restore()


if __name__=="__main__":
    {"preflight":preflight,"drill":drill,"restore":restore,"proof":proof}[sys.argv[1]]()

