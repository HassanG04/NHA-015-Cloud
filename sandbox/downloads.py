"""Session-only passwordless membership and exports through CloudFront's signed HTTPS origin."""
import base64
import csv
import hashlib
import io
import json
import os
import re
import secrets

import boto3
from botocore.exceptions import ClientError

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mokhber | Dataset library</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#142e44;background:#f2f6fa;font:17px/1.55 system-ui,sans-serif}
main{max-width:720px;margin:5vh auto;padding:clamp(20px,5vw,46px)}
section{border:1px solid #ccd8e2;border-radius:18px;padding:24px;background:white}
small{font-weight:bold;letter-spacing:2px;color:#056753}h1{font-size:clamp(30px,6vw,46px);line-height:1.1;letter-spacing:-1px}
p{color:#455c73}button,input{padding:12px 16px;border-radius:9px;font:inherit}
button{cursor:pointer;border:0;color:white;font-weight:600;background:#12364f;margin:6px 5px 6px 0}
button:disabled{opacity:.45;cursor:default}#join{background:#006854}input{width:100%;border:1px solid #91a6b8;margin:6px 0 12px}
label{display:block;margin-top:20px;font-weight:600}output{display:block;overflow-wrap:anywhere;color:#075743;font-weight:600}
</style>
<main><small>MOKHBER &nbsp; / &nbsp; DATA LIBRARY</small><h1>News datasets</h1>
<p>Download the latest processed news index. Each record includes a publisher link, language, category, publication date and scoring status. No article bodies are included.</p>
<section><strong>New reader?</strong><p>Register for a free, anonymous account. Save your access code to sign in again during this lab session. No email or password needed.</p>
<button id="join">Register</button>
<output id="created"></output>
<label for="code">Member access code</label>
<input type="password" id="code" autocomplete="off" spellcheck="false" maxlength="60" placeholder="Enter your code">
<button id="login">Sign in</button>
<button id="csv" disabled>CSV ↓</button><button id="json" disabled>JSON ↓</button>
<button id="logout" hidden>Sign out</button>
<p id="state" role="status"></p></section>
<p>Accounts and files expire with the AWS Academy sandbox. Keep your access code private.</p></main>
<script>
const el=id=>document.getElementById(id);
function member(on){el('csv').disabled=el('json').disabled=!on;el('logout').hidden=!on}
el('code').oninput=()=>{member(false);el('created').textContent=''};
el('logout').onclick=()=>{member(false);el('created').textContent=el('state').textContent=el('code').value=''};
async function send(action){
 const body=JSON.stringify({action,code:action==='join'?'':el('code').value.trim()});
 const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(body));
 const hash=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
 const res=await fetch('/',{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','x-amz-content-sha256':hash},body});
 if(!res.ok){if(res.status===403)member(false);throw Error(res.status===403?'Enter a valid member code.':'Service unavailable. Try again shortly.')}
 if(action==='join'){
   el('code').value=(await res.json()).code;el('created').textContent='Save your code now: '+el('code').value;
 }else if(action!=='login'){
   const a=document.createElement('a');a.download='mokhber.'+action;a.href=URL.createObjectURL(await res.blob());a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000);
 }
 member(true);el('state').textContent=action==='join'?'Registered and signed in.':action==='login'?'Signed in.':'Download ready.';
}
for(const name of ['join','login','csv','json'])el(name).onclick=async()=>{el(name).disabled=true;try{await send(name)}catch(e){el('state').textContent=e.message}finally{if(name==='join'||name==='login'||!el('logout').hidden)el(name).disabled=false}};
</script></html>"""

FIELDS=("source","language","category","published_date","url","sentiment","scraped_at")


def reply(status, body="", mime="text/plain", **headers):
    return {"statusCode":status,"headers":{"content-type":mime+"; charset=utf-8",
        "cache-control":"private, no-store","x-content-type-options":"nosniff",
        "referrer-policy":"no-referrer","content-security-policy":
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        **headers},"body":body}


def handler(event, context):
    method=event.get("requestContext",{}).get("http",{}).get("method")
    if event.get("rawPath")!="/":
        return reply(404)
    if method=="GET":
        return reply(200,PAGE,"text/html")
    if method!="POST":
        return reply(405)
    if event.get("headers",{}).get("content-type","").split(";")[0]!="application/json":
        return reply(415)
    body=event.get("body") or ""
    if len(body)>512:
        return reply(413)
    try:
        item=json.loads(base64.b64decode(body,validate=True) if event.get("isBase64Encoded") else body)
        if not isinstance(item,dict):
            return reply(400)
    except (ValueError,UnicodeError):
        return reply(400)
    action=item.get("action")
    if action not in ("join","login","csv","json"):
        return reply(400)
    code=secrets.token_urlsafe(32) if action=="join" else item.get("code")
    if not isinstance(code,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",code):
        return reply(403)
    key="members/"+hashlib.sha256(code.encode()).hexdigest()
    bucket=os.environ["BUCKET"]
    s3=boto3.client("s3")
    try:
        if action=="join":
            s3.put_object(Bucket=bucket,Key=key,Body=b"active",IfNoneMatch="*")
            return reply(201,json.dumps({"code":code}),"application/json")
        s3.head_object(Bucket=bucket,Key=key)
    except ClientError:
        return reply(403)
    if action=="login":
        return reply(200,"Signed in")
    try:
        obj=s3.get_object(Bucket=bucket,Key="processed/latest.json")
        rows=json.loads(obj["Body"].read(2000000))
        rows=[{f:str(row.get(f) or "") for f in FIELDS} for row in rows[:250]]
    except (ClientError,ValueError,TypeError,AttributeError):
        return reply(503)
    if not rows:
        return reply(503)
    if action=="json":
        data=json.dumps(rows,ensure_ascii=False)
    else:
        buf=io.StringIO(newline="")
        writer=csv.writer(buf)
        writer.writerow(FIELDS)
        for row in rows:
            writer.writerow(["'"+v if v.lstrip().startswith(("=","+","-","@")) or v.startswith(("\n","\r","\t")) else v for v in row.values()])
        data="\ufeff"+buf.getvalue()
    return reply(200,data,"application/json" if action=="json" else "text/csv",
                 **{"content-disposition":"attachment; filename=mokhber."+action})

