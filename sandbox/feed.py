"""Collect public headlines and links, then publish a normalized metadata index."""
import datetime as dt
import email.utils
import json
import os
from urllib.parse import urlsplit
import subprocess
import urllib.request
import xml.etree.ElementTree as ET


def sql(statement, data=None):
    return subprocess.run(["runuser","-u","postgres","--","psql","-XAtq","-v","ON_ERROR_STOP=1","-c",statement],
                          input=data, text=True, stdout=subprocess.PIPE,check=True).stdout.strip()


INDEX = {"Ahram":"gate.ahram.org.eg", "GomhuriaOnline":"gomhuriaonline.com", "youm7":"youm7.com"}


def publisher_matches(item, domain):
    element = item.find("source")
    host = urlsplit(element.get("url","")).hostname if element is not None else None
    return host in {domain,"www."+domain}


def collect():
    now=dt.datetime.now(dt.timezone.utc)
    rows=[]
    feeds=[
        ("bbc","en","https://feeds.bbci.co.uk/news/world/rss.xml"),
        ("bbc","ar","https://feeds.bbci.co.uk/arabic/rss.xml"),
        ("nytimes","en","https://rss.nytimes.com/services/xml/rss/nyt/World.xml"),
        ("theguardian","en","https://www.theguardian.com/world/rss")]
    for name,domain in INDEX.items():
        feeds.append((name,"ar","https://news.google.com/rss/search?q=site%3A"+domain+"&hl=ar&gl=EG&ceid=EG:ar"))
    for source,lang,url in feeds:
        try:
            with urllib.request.urlopen(url,timeout=12) as r:
                articles=ET.fromstring(r.read(2000000)).findall("./channel/item")
            count=0
            for item in articles:
                if count>=20:
                    break
                if source in INDEX and not publisher_matches(item,INDEX[source]):
                    continue
                title,link=item.findtext("title"),item.findtext("link")
                if not title or not link or not link.startswith("https://"):
                    continue
                if source in INDEX and urlsplit(link).hostname!="news.google.com":
                    continue
                count+=1
                try:
                    stamp=email.utils.parsedate_to_datetime(item.findtext("pubDate")).isoformat()
                except (ValueError,TypeError,AttributeError):
                    stamp=""
                rows.append(dict(title=title,url=link,source=source,language=lang,category="General" if source in INDEX else "World",
                                 published_date=stamp,scraped_at=now.isoformat(),sentiment="Unscored"))
        except Exception as error:
            print(source,lang,type(error).__name__,flush=True)
    return list({row["url"]:row for row in rows}.values())


def publish():
    data=sql("SELECT coalesce(json_agg(t),'[]') FROM (SELECT source,language,category,published_date,"
             "url,sentiment,scraped_at FROM news ORDER BY inserted_at DESC,id DESC LIMIT 250) t")
    if not json.loads(data):
        raise RuntimeError("Refusing to publish an empty index")
    subprocess.run(["aws","s3","cp","-","s3://"+os.environ["BUCKET"]+"/processed/latest.json",
                    "--content-type","application/json","--only-show-errors"],input=data.encode(),check=True)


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
    publish()
    print(len(rows), "processed", sorted({r["source"] for r in rows}))

