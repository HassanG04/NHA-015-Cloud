"""Session-only ingestion of public RSS metadata. No publisher API keys required."""
import datetime as dt
import email.utils
import json
import os
import subprocess
import urllib.request
import xml.etree.ElementTree as ET


def sql(statement, data=None):
    return subprocess.run(["runuser","-u","postgres","--","psql","-XAtq","-v","ON_ERROR_STOP=1","-c",statement],
                          input=data, text=True, stdout=subprocess.PIPE,check=True).stdout.strip()


def collect():
    now=dt.datetime.now(dt.timezone.utc)
    rows=[]
    for source,lang,url in [
        ("bbc","en","https://feeds.bbci.co.uk/news/world/rss.xml"),
        ("bbc","ar","https://feeds.bbci.co.uk/arabic/rss.xml"),
        ("theguardian","en","https://www.theguardian.com/world/rss")]:
        try:
            with urllib.request.urlopen(url,timeout=12) as r:
                articles=ET.fromstring(r.read(2000000)).findall("./channel/item")
            for item in articles[:20]:
                title,link=item.findtext("title"),item.findtext("link")
                if not title or not link or not link.startswith("https://"):
                    continue
                stamp=email.utils.parsedate_to_datetime(item.findtext("pubDate")).isoformat()
                rows.append(dict(title=title,url=link,source=source,language=lang,category="World",
                                 published_date=stamp,scraped_at=now.isoformat(),sentiment="Unscored"))
        except Exception as error:
            print(source,lang,type(error).__name__,flush=True)
    return rows


if __name__=="__main__":
    if sql("select pg_is_in_recovery()")!="f":
        raise SystemExit(0)
    rows=collect()
    if not rows:
        raise RuntimeError("No live items. Previous articles retained.")
    key=dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    location="s3://"+os.environ["BUCKET"]+"/raw/feeds/"+key+".json"
    subprocess.run(["aws","s3","cp","-",location,"--only-show-errors"],input=json.dumps(rows).encode(),check=True)
    import csv,io
    buf=io.StringIO()
    writer=csv.writer(buf)
    fields="title,url,source,language,category,published_date,scraped_at,sentiment"
    for row in rows:
        writer.writerow([row[k] for k in fields.split(",")])
    sql("BEGIN; CREATE TEMP TABLE stage (LIKE news INCLUDING DEFAULTS); "
        f"COPY stage({fields}) FROM STDIN CSV; "
        f"INSERT INTO news({fields}) SELECT {fields} FROM stage ON CONFLICT(url) DO NOTHING; COMMIT;",buf.getvalue())
    print(len(rows),location)

