"""Test the CloudFront distribution without printing membership credentials."""
import hashlib
import csv
import io
import json
import urllib.request
import urllib.error


def check(url):
    def request(action, code="", expected=200):
        body=json.dumps(dict(action=action,code=code)).encode()
        req=urllib.request.Request(url+"/",data=body,headers={"Content-Type":"application/json",
            "x-amz-content-sha256":hashlib.sha256(body).hexdigest()})
        try:
            with urllib.request.urlopen(req,timeout=20) as response:
                status,data=response.status,response.read()
                if "no-store" not in response.headers.get("Cache-Control",""):
                    raise RuntimeError("Response is cacheable")
        except urllib.error.HTTPError as error:
            status,data=error.code,b""
        print(action,status)
        if status!=expected:
            raise RuntimeError("Unexpected HTTP response")
        return data

    request("csv",expected=403)
    request("json","x"*43,403)
    token=json.loads(request("join",expected=201))["code"]
    request("login",token)
    rows=json.loads(request("json",token))
    records=list(csv.DictReader(io.StringIO(request("csv",token).decode("utf-8-sig"))))
    if not rows or not records or set(rows[0])!=set(records[0]) or "full_text" in rows[0]:
        raise RuntimeError("Invalid export")
    print("JSON",len(rows),"CSV",len(records),sorted({r["source"] for r in rows}))


if __name__=="__main__":
    import run
    check(run.params(run.cf.describe_stacks(StackName="mokhber-downloads")["Stacks"][0])["URL"])

