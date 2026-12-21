"""Lab-only deployment. All paths relative to the checked out repository."""
import argparse
import base64
import json
from pathlib import Path
import re
import shutil
import uuid
import subprocess
import time
from urllib.request import urlopen
from botocore.exceptions import ClientError
from urllib.error import HTTPError
import boto3

BASE = Path(__file__).resolve().parents[1]
TF = shutil.which("terraform") or str(BASE/".tools/terraform.exe")
IMAGES = {k.lower(): f"Scrapers/{k}" for k in ["BBC","nyt","guardian","youm7","ahram","gomhuria"]}
IMAGES.update(web="Streamlit", loader="loader", english="processor", arabic="processor")


def run(*args, capture=False, **kw):
    return subprocess.run(args, cwd=BASE, check=True, stdout=subprocess.PIPE if capture else None,
                          **kw).stdout


def tf(*args, **kw):
    return run(TF, "-chdir=infra", *args, **kw)


def bootstrap():
    s3 = session.client("s3")
    bucket = cfg["bucket"]
    owned = [b["Name"] for b in s3.list_buckets()["Buckets"]]
    for b in [bucket, bucket+"-state"]:
        if b not in owned:
            loc = {} if region=="us-east-1" else {"CreateBucketConfiguration":{"LocationConstraint":region}}
            s3.create_bucket(Bucket=b, **loc)
            s3.put_bucket_tagging(Bucket=b,Tagging={"TagSet":[{"Key":"MokhberLab","Value":name}]})
        tags = s3.get_bucket_tagging(Bucket=b)["TagSet"]
        if {"Key":"MokhberLab","Value":name} not in tags:
            raise RuntimeError("Refusing to configure unrelated bucket")
        s3.put_public_access_block(Bucket=b,PublicAccessBlockConfiguration=dict(
            BlockPublicAcls=True,IgnorePublicAcls=True,BlockPublicPolicy=True,RestrictPublicBuckets=True))
        s3.put_bucket_versioning(Bucket=b,VersioningConfiguration={"Status":"Enabled"})
        s3.put_bucket_encryption(Bucket=b,ServerSideEncryptionConfiguration={
            "Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]})
    for key in IMAGES:
        try:
            ecr.create_repository(repositoryName=f"{name}/{key}",imageTagMutability="IMMUTABLE",
                                  imageScanningConfiguration={"scanOnPush":True})
        except ecr.exceptions.RepositoryAlreadyExistsException:
            pass


def publish():
    auth = ecr.get_authorization_token()["authorizationData"][0]
    user, pwd = base64.b64decode(auth["authorizationToken"]).split(b":",1)
    run("docker","login","--username",user.decode(),"--password-stdin",auth["proxyEndpoint"],input=pwd)
    images = {}
    tag = uuid.uuid4().hex
    for key, folder in IMAGES.items():
        repo = name+"/"+key
        uri = auth["proxyEndpoint"].split("//")[1]+"/"+repo
        dockerfile = folder+("/"+key+"_processor" if folder=="processor" else "")+"/Dockerfile"
        run("docker","buildx","build","--platform","linux/amd64","--provenance=false","--push",
            "-f",dockerfile,"-t",uri+":"+tag,folder)
        digest = ecr.describe_images(repositoryName=repo,imageIds=[{"imageTag":tag}])["imageDetails"][0]["imageDigest"]
        images[key] = uri+"@"+digest
    session.client("s3").put_object(Bucket=cfg["bucket"]+"-state",Key="images.json",Body=json.dumps(images).encode())


def init():
    # Dedicated state bucket. Task roles never have access to this bucket.
    state = cfg["bucket"]+"-state"
    (BASE/"infra/backend.generated.tf").write_text('terraform {\n  backend "s3" {}\n}\n')
    tf("init","-input=false","-reconfigure","-backend-config=bucket="+state,
       "-backend-config=key=lab/terraform.tfstate","-backend-config=region="+region,
       "-backend-config=encrypt=true","-backend-config=use_lockfile=true")
    cfg["images"] = json.loads(session.client("s3").get_object(Bucket=state,Key="images.json")["Body"].read())
    (BASE/"infra/lab.auto.tfvars.json").write_text(json.dumps(cfg))


def apply(stage):
    tf("plan","-input=false","-var=stage="+stage,"-out=lab.tfplan")
    tf("apply","-input=false","lab.tfplan")


def task(rt, job):
    result = ecs.run_task(cluster=rt["cluster"],taskDefinition=rt[job],launchType="FARGATE",
        networkConfiguration={"awsvpcConfiguration":{"subnets":rt["subnets"],"securityGroups":[rt["sg"]],
                                                     "assignPublicIp":"DISABLED"}})
    if result["failures"] or not result["tasks"]:
        raise RuntimeError(result["failures"])
    args = dict(cluster=rt["cluster"],tasks=[result["tasks"][0]["taskArn"]])
    ecs.get_waiter("tasks_stopped").wait(**args,WaiterConfig={"Delay":10,"MaxAttempts":180})
    job_result = ecs.describe_tasks(**args)["tasks"][0]
    if not job_result["containers"] or job_result["containers"][0].get("exitCode")!=0:
        raise RuntimeError(job_result.get("stoppedReason","Job failed"))


def runtime():
    return json.loads(tf("output","-json","runtime",capture=True))


def smoke(rt):
    for _ in range(24):
        try:
            with urlopen(rt["url"]+"/_stcore/health",timeout=8) as r:
                if r.status==200 and r.read().strip()==b"ok":
                    break
        except OSError:
            pass
        time.sleep(5)
    else:
        raise RuntimeError("Dashboard health check failed")
    import urllib.request
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):
            return None
    try:
        urllib.request.build_opener(NoRedirect).open(rt["url"]+"/exports/json?ids=1",timeout=8)
    except HTTPError as exc:
        if exc.code==302 and ".amazoncognito.com/" in exc.headers.get("Location",""):
            return
    raise RuntimeError("Unauthenticated export did not redirect to Cognito")


def resources():
    state_bucket=cfg["bucket"]+"-state"
    s3=session.client("s3")
    try:
        s3.head_object(Bucket=state_bucket,Key="lab/terraform.tfstate")
    except ClientError as error:
        if error.response["Error"]["Code"]=="404":
            return set()
        raise
    return set(tf("state", "list", capture=True).decode().splitlines())


def down():
    # Disable new starts before draining jobs. Avoid a redundant full apply during recovery.
    names = resources()
    if not names:
        print("Lab state is empty. Verify account, region and retained charges.")
        return
    scheduler=session.client("scheduler")
    if "aws_scheduler_schedule.quarter_hour" in names:
        try:
            schedule=scheduler.get_schedule(Name=name)
            scheduler.update_schedule(Name=name,FlexibleTimeWindow=schedule["FlexibleTimeWindow"],
                Target=schedule["Target"],ScheduleExpression=schedule["ScheduleExpression"],State="DISABLED")
        except scheduler.exceptions.ResourceNotFoundException:
            pass
    flow=session.client("stepfunctions")
    arn=f"arn:aws:states:{region}:{cfg['account']}:stateMachine:{name}"
    for _ in range(180):
        if "aws_sfn_state_machine.flow" not in names:
            break
        try:
            if not flow.list_executions(stateMachineArn=arn,statusFilter="RUNNING")["executions"]:
                break
        except flow.exceptions.StateMachineDoesNotExist:
            break
        time.sleep(10)
    else:
        raise RuntimeError("Workflow still running. Inspect it and retry down.")
    # Reject a mismatched state before destroying anything.
    if tf("state", "list", capture=True).strip():
        state=json.loads(tf("show","-json",capture=True))
        resources=state.get("values",{}).get("root_module",{}).get("resources",[])
        for resource in resources:
            if resource["mode"]=="managed":
                tags=resource["values"].get("tags_all") or {}
                if "Environment" in tags and tags["Environment"]!=name:
                    raise RuntimeError("Unexpected environment in state")
    tf("plan","-destroy","-input=false","-out=lab.tfplan")
    tf("apply","-input=false","lab.tfplan")
    if tf("state","list",capture=True).strip():
        raise RuntimeError("Terraform still tracks resources")
    print("Lab stack removed. Check charges for retained S3, ECR, secrets, DNS, snapshots and logs.")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["check","bootstrap","publish","up","session","down","smoke"])
    parser.add_argument("--config",default="ops/lab.json")
    parser.add_argument("--minutes",type=int,default=90)
    parser.add_argument("--confirm-account")
    args=parser.parse_args()
    cfg=json.loads(Path(args.config).read_text())
    name,region=cfg["name"],cfg["region"]
    if name!="mokhber-lab" or cfg.get("production") or cfg.get("account")=="123456789012":
        parser.error("Use a configured mokhber-lab account")
    if not re.fullmatch(r"[a-z0-9-]{3,56}",cfg["bucket"]):
        parser.error("Use a dedicated bucket prefix")
    session=boto3.Session(region_name=region)
    account=session.client("sts").get_caller_identity()["Account"]
    if account!=cfg["account"] or (args.action!="check" and args.confirm_account!=account):
        parser.error("Account mismatch or missing --confirm-account")
    ecr=session.client("ecr")
    ecs=session.client("ecs")
    if args.action=="check":
        session.client("acm").describe_certificate(CertificateArn=cfg["certificate_arn"])
        session.client("route53").get_hosted_zone(Id=cfg["zone_id"])
        session.client("secretsmanager").describe_secret(SecretId=cfg["secret_arn"])
        print("Account and dependencies visible. Verify credits, quota and session expiry in Learner Lab.")
    elif args.action=="bootstrap":
        bootstrap()
    elif args.action=="publish":
        publish()
    else:
        init()
        if args.action=="down":
            down()
        elif args.action=="smoke":
            smoke(runtime())
        else:
            if not 1<=args.minutes<=180:
                parser.error("Choose 1–180 minutes and leave time for teardown")
            if resources():
                parser.error("Existing deployment detected. Use smoke or inspect the state and run down first.")
            end=time.monotonic()+args.minutes*60
            try:
                apply("setup")
                rt=runtime()
                task(rt,"migrate")
                task(rt,"loader")
                apply("ready")
                smoke(rt)
                apply("active")
                print(rt["url"],flush=True)
                if args.action=="session":
                    time.sleep(max(0,end-time.monotonic()))
            finally:
                if args.action=="session":
                    down()

