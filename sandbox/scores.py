"""CloudShell bridge for a bounded, local Gemini demonstration."""
import base64
import json
from pathlib import Path
import sys


def validated(rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=6:
        raise ValueError("Expected up to six rows")
    for row in rows:
        if set(row)!={"url","sentiment"} or row["sentiment"] not in ("Positive","Negative","Neutral"):
            raise ValueError("Invalid label")
        if not isinstance(row["url"],str) or not row["url"].startswith("https://") or len(row["url"])>3000:
            raise ValueError("Invalid URL")
    return rows


if __name__=="__main__":
    import run
    if sys.argv[1:]==["sample"]:
        files=run.s3.list_objects_v2(Bucket=run.bucket,Prefix="raw/feeds/")["Contents"]
        run.s3.download_file(run.bucket,files[-1]["Key"],str(Path.home()/"sample.json"))
    elif sys.argv[1:]==["apply"]:
        rows=validated(json.loads((Path.home()/"scores.json").read_text()))
        data=base64.b64encode(json.dumps(rows).encode()).decode()
        run.command(run.params(run.stack())["Primary"],f"""set -e
cd /opt/news
BUCKET={run.bucket} AWS_DEFAULT_REGION=us-east-1 python3 - <<'PY'
import feed
if feed.sql("SELECT pg_is_in_recovery()")!="f":
    raise RuntimeError("Not writer")
print(feed.sql("WITH changed AS (UPDATE news n SET sentiment=s.sentiment FROM json_to_recordset("
               "convert_from(decode('{data}','base64'),'UTF8')::json) AS s(url text,sentiment text) "
               "WHERE n.url=s.url RETURNING n.id) SELECT count(*) FROM changed"))
feed.publish()
PY""")
    else:
        raise SystemExit("Use sample or apply")

