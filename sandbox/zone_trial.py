"""Temporary three-host Mokhber zone drill in AWS Academy. Run beside run.py."""
import datetime as dt
import json
from pathlib import Path
import secrets
import sys
import time

HERE = Path(__file__).resolve().parent
NAME = "mokhber-az-drill"
A, B = "10.20.40.10", "10.20.41.10"


def log(*args):
    print(dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S"), *args, flush=True)


def build(existing):
    template = json.loads((HERE / "cloud-foundations.json").read_text())
    src = template["Resources"]
    keep = "Edge Web Db Readers App Read Streaming PostgresA PostgresB LoadBalancer Targets Http".split()
    keep += [t + z for z in "AB" for t in ("Public","Private","Data","PublicRoute","PrivateRoute","DataRoute")]
    resources = {k: src[k] for k in keep}
    template["Resources"] = resources
    del template["Outputs"]["Group"]
    for i, z in enumerate("AB"):
        for tier, octet in [("Public",50),("Private",30),("Data",40)]:
            resources[tier+z]["Properties"]["CidrBlock"] = f"10.20.{octet+i}.0/24"
        db = resources["Postgres"+z]
        db["DependsOn"] = ["DataRoute"+z,"Streaming","Read"]
        db["Properties"]["Tags"][0]["Value"] = "Mokhber-Trial-PG-"+z
    web = src["Launch"]["Properties"]["LaunchTemplateData"]["UserData"]
    host = json.loads(json.dumps(resources["PostgresA"]))
    host["DependsOn"] = ["PrivateRouteA","App"]
    host["Properties"].update(PrivateIpAddress="10.20.30.10",SubnetId={"Ref":"PrivateA"},
                              SecurityGroupIds=[{"Ref":"Web"}],UserData=web,
                              Tags=[{"Key":"Name","Value":"Mokhber-Trial-Web"}])
    resources["TrialWeb"] = host
    survivor = resources["PostgresB"]["Properties"]
    survivor["SecurityGroupIds"].append({"Ref":"Web"})
    # Co-locate the second web process on the surviving database in this small lab.
    web_script = web["Fn::Base64"]["Fn::Join"][1][-1]
    survivor["UserData"]["Fn::Base64"]["Fn::Join"][1][-1] += "\n" + web_script
    resources["LoadBalancer"]["DependsOn"] = ["PublicRouteA","PublicRouteB"]
    resources["Targets"]["Properties"]["Targets"] = [{"Id":{"Ref":n}} for n in ["TrialWeb","PostgresB"]]
    resources["Isolation"] = {"Type":"AWS::EC2::NetworkAcl","Properties":{"VpcId":existing["Network"]}}
    def adjust(v):
        if isinstance(v,dict):
            if set(v)=={"Ref"} and v["Ref"] in ("Network","TableA","TableB","EdgeTable"):
                return existing[v["Ref"]]
            return {k:adjust(x) for k,x in v.items()}
        if isinstance(v,list):
            return [adjust(x) for x in v]
        if isinstance(v,str):
            return (v.replace("10.20.20.10",A).replace("10.20.21.10",B)
                    .replace("10.20.10.0/23","10.20.30.0/23 scram-sha-256\nhostssl postgres reader "+B+"/32"))
        return v
    return adjust(template)


def ids(stack):
    return {r["LogicalResourceId"]:r["PhysicalResourceId"] for r in
            run.cf.list_stack_resources(StackName=stack)["StackResourceSummaries"] if "PhysicalResourceId" in r}


def launch():
    live = run.cf.describe_stacks(StackName="mokhber-sandbox")["Stacks"][0]
    inputs = {p["ParameterKey"]:p["ParameterValue"] for p in live["Parameters"]}
    inputs["Bucket"] = run.bucket
    if (inputs["ZoneA"],inputs["ZoneB"]) != ("us-east-1a","us-east-1b"):
        raise RuntimeError("Unexpected placement")
    template = json.dumps(build(ids(live["StackId"])),separators=(",",":"))
    run.cf.validate_template(TemplateBody=template)
    running = sum(len(r["Instances"]) for r in run.ec.describe_instances(Filters=[
        {"Name":"instance-state-name","Values":["running","pending"]}])["Reservations"])
    if running>6 or run.bucket in [b["Name"] for b in run.s3.list_buckets()["Buckets"]]:
        raise RuntimeError("Capacity or existing test bucket")
    run.s3.create_bucket(Bucket=run.bucket)
    run.s3.put_public_access_block(Bucket=run.bucket,PublicAccessBlockConfiguration=dict(
        BlockPublicAcls=True,IgnorePublicAcls=True,BlockPublicPolicy=True,RestrictPublicBuckets=True))
    run.s3.upload_file(str(HERE/"app.tar.gz"),run.bucket,"code/app.tar.gz")
    for key in ("reader","replica"):
        run.s3.put_object(Bucket=run.bucket,Key="private/"+key,Body=secrets.token_hex(24).encode(),
                          ServerSideEncryption="AES256",IfNoneMatch="*")
    run.cf.create_stack(StackName=NAME,TemplateBody=template,TimeoutInMinutes=20,OnFailure="ROLLBACK",
        Parameters=[dict(ParameterKey=k,ParameterValue=v) for k,v in inputs.items()])
    log("Created test stack",NAME)


def setup():
    import upgrade
    path = HERE / "recover.py"
    if "10.20.20.10" in path.read_text():
        raise RuntimeError("Use a separate extracted directory and adjust the test writer address first")
    upgrade.apply()


if __name__=="__main__":
    import run
    run.name = NAME
    run.bucket = NAME+"-"+run.account
    {"launch":launch,"setup":setup,"status":run.status}[sys.argv[1]]()

