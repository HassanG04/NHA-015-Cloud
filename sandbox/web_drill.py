"""Reversible Streamlit outage on one healthy sandbox target. Run in AWS CloudShell."""
import datetime
import time
import run
from smoke import probe


def report(*values):
    print(datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M:%S"), *values, flush=True)


def drill():
    p=run.params(run.stack())
    viewer=run.params(run.cf.describe_stacks(StackName="mokhber-viewer")["Stacks"][0])["URL"]
    check=probe.replace("ALB_ADDRESS",viewer.replace("https://","wss://"))
    elb=run.S.client("elbv2")
    group=run.S.client("autoscaling")
    def health():
        return {t["Target"]["Id"]:t["TargetHealth"]["State"] for t in
                elb.describe_target_health(TargetGroupArn=p["Targets"])["TargetHealthDescriptions"]}
    def fleet():
        row=group.describe_auto_scaling_groups(AutoScalingGroupNames=[p["Group"]])["AutoScalingGroups"][0]
        return {i["InstanceId"]:i["AvailabilityZone"] for i in row["Instances"] if i["LifecycleState"]=="InService"}
    def ready():
        zones=fleet()
        return {v:zones[v] for v,state in health().items() if state=="healthy" and v in zones}
    targets=ready()
    if len(targets)!=2 or len(set(targets.values()))!=2 or len(health())!=2:
        raise RuntimeError("Require exactly two healthy servers in different zones")
    a,b=sorted(targets,key=targets.get)
    report("BASELINE",sorted(targets.values()))
    run.command(b,check)
    if targets!=ready():
        raise RuntimeError("Fleet changed")
    try:
        run.command(a,"set -e\nsystemd-run --on-active=150s /usr/bin/systemctl start mokhber\nsystemctl stop mokhber\n! systemctl is-active --quiet mokhber")
        report("STOPPED",targets[a],"Streamlit only")
        for _ in range(20):
            states=health()
            if states.get(b)!="healthy":
                raise RuntimeError("Survivor unhealthy")
            if states.get(a)!="healthy":
                break
            time.sleep(4)
        if set(ready())!={b}:
            raise RuntimeError("Could not isolate the healthy target")
        report("ISOLATED",targets[a],states.get(a,"removed"),targets[b],states[b])
        run.command(b,check)
        if set(ready())!={b}:
            raise RuntimeError("Healthy pool changed during probe")
        report("FRESH HTTPS SESSION PASSED",targets[b])
    finally:
        if a in fleet():
            run.command(a,"systemctl start mokhber && systemctl is-active mokhber")
        else:
            report("Auto Scaling is replacing the stopped target")
        for _ in range(70):
            current=ready()
            if len(set(current.values()))>=2:
                report("RESTORED", sorted(current.values()))
                run.command(next(iter(current)),check)
                break
            time.sleep(5)
        else:
            raise RuntimeError("Fleet has not recovered")


if __name__=="__main__":
    drill()
