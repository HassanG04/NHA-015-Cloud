"""Execute only in the Cloud Foundations us-east-1 lab. No credentials in the bundle."""
import boto3, io, json, os, secrets, sys, time
from pathlib import Path
import botocore.exceptions as errors

ROOT=Path(__file__).resolve().parent
S=boto3.Session(region_name="us-east-1")
cf=S.client("cloudformation")
ec=S.client("ec2")
s3=S.client("s3")
name="mokhber-sandbox"
account=S.client("sts").get_caller_identity()["Account"]
bucket=name+"-"+account

def stack():
    return cf.describe_stacks(StackName=name)["Stacks"][0]

def params(st):
    return {o["OutputKey"]:o["OutputValue"] for o in st.get("Outputs",[])}

def deploy():
    try:
        print("Already exists:",stack()["StackStatus"])
        return
    except errors.ClientError as exc:
        if "does not exist" not in str(exc):
            raise
    body=(ROOT/"cloud-foundations.json").read_text()
    cf.validate_template(TemplateBody=body)
    running=sum(len(r["Instances"]) for r in ec.describe_instances(Filters=[
        {"Name":"instance-state-name","Values":["running","pending"]}])["Reservations"])
    print("Current instances",running)
    if running>3:
        raise RuntimeError("Not enough headroom for 4 web nodes and 2 database nodes")
    zones=sorted(z["ZoneName"] for z in ec.describe_availability_zones()["AvailabilityZones"]
                 if z["State"]=="available" and z["ZoneType"]=="availability-zone")[:2]
    images=ec.describe_images(Owners=["amazon"],Filters=[{"Name":"name","Values":["al2023-ami-2023.*-kernel-6.1-x86_64"]},
        {"Name":"state","Values":["available"]}])["Images"]
    image=max(images,key=lambda i:i["CreationDate"])["ImageId"]
    print("Zones:",zones,"Image:",image)
    if bucket not in [b["Name"] for b in s3.list_buckets()["Buckets"]]:
        s3.create_bucket(Bucket=bucket)
        s3.put_object(Bucket=bucket,Key="owner/mokhber",Body=b"Cloud Foundations")
    else:
        s3.head_object(Bucket=bucket,Key="owner/mokhber")
    s3.put_public_access_block(Bucket=bucket,PublicAccessBlockConfiguration=dict(
        BlockPublicAcls=True,IgnorePublicAcls=True,BlockPublicPolicy=True,RestrictPublicBuckets=True))
    s3.upload_file(str(ROOT/"app.tar.gz"),bucket,"code/app.tar.gz")
    for key in ("replica","reader"):
        try:
            s3.put_object(Bucket=bucket,Key="private/"+key,Body=secrets.token_hex(24).encode(),
                          ServerSideEncryption="AES256",IfNoneMatch="*")
        except errors.ClientError as exc:
            if exc.response["Error"]["Code"]!="PreconditionFailed":
                raise
    inputs=dict(ZoneA=zones[0],ZoneB=zones[1],Image=image,Bucket=bucket)
    cf.create_stack(StackName=name,TemplateBody=body,TimeoutInMinutes=25,OnFailure="ROLLBACK",
                    Parameters=[dict(ParameterKey=k,ParameterValue=v) for k,v in inputs.items()],
                    Tags=[{"Key":"Project","Value":"Mokhber-Foundations"}])
    print("Submitted",name)

def status():
    st=stack()
    print(st["StackStatus"])
    if st["StackStatus"] not in ("CREATE_COMPLETE","UPDATE_COMPLETE"):
        events=cf.describe_stack_events(StackName=name)["StackEvents"]
        for ev in events:
            if "FAILED" in ev["ResourceStatus"] and "cancelled" not in ev.get("ResourceStatusReason","").lower():
                print(ev["LogicalResourceId"],ev.get("ResourceStatusReason","")[:280])
        print("Latest",events[0]["LogicalResourceId"],events[0]["ResourceStatus"])
    for item in s3.list_objects_v2(Bucket=bucket,Prefix="status/").get("Contents",[]):
        print(item["Key"],s3.get_object(Bucket=bucket,Key=item["Key"])["Body"].read().decode()[:80])
    print("RSS snapshots",s3.list_objects_v2(Bucket=bucket,Prefix="raw/")["KeyCount"])
    p=params(st)
    if not p: return
    print(p["URL"])
    for t in S.client("elbv2").describe_target_health(TargetGroupArn=p["Targets"])["TargetHealthDescriptions"]:
        print(t["Target"]["Id"],t["TargetHealth"]["State"])
    for r in ec.describe_instances(Filters=[{"Name":"tag:Name","Values":["Mokhber-*"]},{"Name":"instance-state-name","Values":["running"]}])["Reservations"]:
        for inst in r["Instances"]:
            print(inst["PrivateIpAddress"],inst["Placement"]["AvailabilityZone"],"public",bool(inst.get("PublicIpAddress")))

def command(instance,script):
    ssm=S.client("ssm")
    cid=ssm.send_command(InstanceIds=[instance],DocumentName="AWS-RunShellScript",Parameters={"commands":[script]})["Command"]["CommandId"]
    for _ in range(40):
        time.sleep(2)
        try:
            result=ssm.get_command_invocation(CommandId=cid,InstanceId=instance)
        except ssm.exceptions.InvocationDoesNotExist:
            continue
        if result["Status"] in ("InProgress","Pending","Delayed"):continue
        print(result["StandardOutputContent"][-800:],result["StandardErrorContent"][-350:])
        if result["Status"]!="Success":
            raise RuntimeError(result["Status"])
        return result["StandardOutputContent"].strip()
    raise TimeoutError("SSM")

def proof():
    p=params(stack())
    for node in ["Primary","Standby"]:
        command(p[node],"""runuser -u postgres -- psql -XAt -c "select pg_is_in_recovery(),id,(select count(*) from news) from proof;select state,sync_state from pg_stat_replication" """)

def promote():
    p=params(stack())
    old=ec.describe_instances(InstanceIds=[p["Primary"]])["Reservations"][0]["Instances"][0]
    if old["State"]["Name"]!="stopped":
        raise RuntimeError("Fence the former primary first. Do not restart it after promotion.")
    command(p["Standby"],"""set -e
test "$(runuser -u postgres -- psql -XAt -c "select pg_is_in_recovery() and exists(select 1 from proof where id='mokhber-replicated')")" = t
runuser -u postgres -- psql -XAt -c 'select pg_promote(true,60)'
runuser -u postgres -- psql -XAt -c "select pg_is_in_recovery(),id from proof"
systemctl start news-import.service""")

if __name__=="__main__":
    {"deploy":deploy,"status":status,"proof":proof,"promote":promote}[sys.argv[1]]()

