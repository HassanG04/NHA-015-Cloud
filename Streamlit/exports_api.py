"""Gunicorn entry point. Only the authenticated ALB target group reaches port 8080."""
import csv
import io
import json
import os
import re
import time
from functools import lru_cache
from urllib.parse import parse_qs
from urllib.request import urlopen

import jwt
import psycopg2

FIELDS = ("title", "summary", "category", "sentiment", "published_date", "source", "url")


@lru_cache(maxsize=8)
def public_key(region, kid):
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,80}", kid):
        raise ValueError("invalid key id")
    with urlopen(f"https://public-keys.auth.elb.{region}.amazonaws.com/{kid}", timeout=4) as res:
        return res.read(8192)


def verified(token):
    header = jwt.get_unverified_header(token)
    if (header.get("signer") != os.environ["ALB_ARN"]
            or header.get("client") != os.environ["CLIENT_ID"]
            or header.get("iss") != os.environ["ISSUER"]
            or int(header["exp"]) <= time.time()):
        return False
    key = public_key(os.environ["AWS_REGION"], header["kid"])
    claims = jwt.decode(token, key, algorithms=["ES256"])
    return bool(claims.get("sub")) and claims.get("email_verified") in (True, "true")


def csv_value(v):
    if isinstance(v, str) and (v.lstrip().startswith(("=", "+", "-", "@")) or v.startswith(("\t","\n","\r"))):
        return "'" + v
    return v


def encode(fmt, rows):
    if fmt == "json":
        return json.dumps([dict(zip(FIELDS, r, strict=True)) for r in rows], ensure_ascii=False).encode()
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(FIELDS)
    for row in rows:
        writer.writerow([csv_value(v) for v in row])
    return buf.getvalue().encode("utf-8-sig")


def application(env, start):
    def reply(status, body=b"", headers=()):
        start(status, [("Cache-Control","private, no-store"), ("X-Content-Type-Options","nosniff"), *headers])
        return [body]

    path = env["PATH_INFO"]
    if path == "/health":
        return reply("200 OK", b"ok")
    if path not in ("/exports/csv", "/exports/json") or env["REQUEST_METHOD"] != "GET":
        return reply("404 Not Found")
    try:
        if not verified(env.get("HTTP_X_AMZN_OIDC_DATA", "")):
            return reply("403 Forbidden")
    except (jwt.PyJWTError, ValueError, TypeError, KeyError, OSError):
        return reply("403 Forbidden")
    strings = parse_qs(env["QUERY_STRING"]).get("ids", [""])[0].split(",")
    if len(strings) > 250 or not all(re.fullmatch("[0-9]{1,10}", v) for v in strings):
        return reply("400 Bad Request")
    sources = [s.strip() for s in os.getenv("EXPORT_SOURCES","").split(",") if s.strip()]
    if not sources:
        return reply("403 Forbidden", b"No publishers approved yet.")
    try:
        conn = psycopg2.connect(host=os.environ["RDS_HOST"], dbname=os.environ["RDS_DB"],
                                user=os.environ["RDS_USER"], password=os.environ["RDS_PASSWORD"],
                                sslmode="require", connect_timeout=5)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT " + ", ".join(FIELDS) + " FROM news WHERE id=ANY(%s) "
                            "AND source=ANY(%s) ORDER BY id DESC", (list(map(int, strings)), sources))
                rows = cur.fetchall()
        finally:
            conn.close()
    except psycopg2.Error:
        return reply("503 Service Unavailable")
    fmt = path.split("/")[-1]
    mime = "application/json" if fmt == "json" else "text/csv"
    return reply("200 OK", encode(fmt, rows), [("Content-Type", mime + "; charset=utf-8"),
                 ("Content-Disposition", f'attachment; filename="mokhber.{fmt}"')])
