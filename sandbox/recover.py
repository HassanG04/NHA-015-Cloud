"""One-way, fail-closed writer recovery after a confirmed EC2 stop. Runs only on the replica."""
import json
import os
import subprocess
import sys
import time


def aws(*args):
    return subprocess.check_output(["aws",*args,"--region","us-east-1","--no-cli-pager"],text=True,timeout=14).strip()


def query(statement):
    return subprocess.check_output(["runuser","-u","postgres","--","psql","-XAtq","-v","ON_ERROR_STOP=1","-c",statement],
                                   text=True,timeout=75).strip()


def owner():
    return aws("s3","cp","s3://"+os.environ["BUCKET"]+"/private/writer","-","--only-show-errors")


def stopped(primary):
    row=json.loads(aws("ec2","describe-instances","--instance-ids",primary,
                       "--query","Reservations[0].Instances[0]","--output","json"))
    return (row["InstanceId"]==primary and row["PrivateIpAddress"]=="10.20.20.10"
            and row["State"]["Name"]=="stopped")


def recover():
    primary=os.environ["PRIMARY"]
    if query("SELECT pg_is_in_recovery()")!="t":
        return "already writer"
    if owner() not in (primary,"standby") or not stopped(primary):
        return "no verified stop"
    time.sleep(20)
    # Never promote based on a failed network probe. Require the bootstrap proof,
    # complete replay and two positive confirmations from EC2.
    ready="""SELECT pg_is_in_recovery() AND NOT pg_is_wal_replay_paused()
        AND pg_last_wal_receive_lsn() = pg_last_wal_replay_lsn()
        AND EXISTS (SELECT 1 FROM proof WHERE id='mokhber-replicated')
        AND NOT EXISTS (SELECT 1 FROM pg_stat_wal_receiver)"""
    if query(ready)!="t" or not stopped(primary):
        return "not ready"
    subprocess.run(["aws","s3","cp","-","s3://"+os.environ["BUCKET"]+"/private/writer",
                    "--region","us-east-1","--only-show-errors"],input=b"standby",check=True,timeout=15)
    if owner()!="standby" or not stopped(primary) or query(ready)!="t":
        raise RuntimeError("Writer fence or replay check failed")
    if query("SELECT pg_promote(true,60)")!="t" or query("SELECT pg_is_in_recovery()")!="f":
        raise RuntimeError("Promotion incomplete")
    subprocess.run(["systemctl","start","--no-block","news-import.service"],check=True)
    return "standby promoted, rebuild the replica pair"


if __name__=="__main__":
    if sys.argv[1:]==["guard"]:
        sys.exit(0 if owner()==os.environ["PRIMARY"] else 1)
    print(recover())

