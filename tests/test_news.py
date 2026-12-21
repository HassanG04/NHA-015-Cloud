import io
import json
import os
import time
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from botocore.exceptions import ClientError
import jwt
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Streamlit"))
import exports_api as exports
from processor.batches import process


class Store:
    class exceptions:
        class NoSuchKey(Exception):
            pass

    def __init__(self):
        self.objects = {}

    def get_paginator(self, method):
        return self

    def paginate(self, Bucket, Prefix):
        for key in list(self.objects):
            if key.startswith(Prefix):
                yield {"Contents":[{"Key":key}]}

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise self.exceptions.NoSuchKey()
        return {"Body":io.BytesIO(self.objects[Key]),"ETag":str(hash(self.objects[Key]))}

    def put_object(self, Bucket, Key, Body, **kw):
        if Key in self.objects and kw.get("IfNoneMatch")=="*":
            raise ClientError({"Error":{"Code":"PreconditionFailed"}},"PutObject")
        if "IfMatch" in kw:
            assert kw["IfMatch"]==str(hash(self.objects[Key]))
        self.objects[Key]=Body
        return {"ETag":str(hash(Body))}


class Pipeline(unittest.TestCase):
    def test_pagination_limit_replay(self):
        for language in ["english","arabic"]:
            store=Store()
            for i,urls in enumerate([["a","b","c"],["a","d"]]):
                store.objects[f"raw/{language}/source/{i}.json"]=json.dumps([{"url":u} for u in urls]).encode()
            def batch():
                process(store,"test",language,lambda r:None,lambda r:("خبر","Neutral"),2)
            batch()
            del store.objects[f"processed/{language}/progress.json"]
            batch()
            batch()
            batch()
            urls=[row["url"] for k,data in store.objects.items() if "/batches/" in k for row in json.loads(data)["rows"]]
            self.assertEqual(sorted(urls),["a","b","c","d"])

    def test_failed_enrichment_retries(self):
        store=Store()
        store.objects["raw/arabic/source/error.json"]=b'[{"url":"a","full_text":"news"}]'
        with self.assertLogs(level="ERROR"),self.assertRaises(RuntimeError):
            process(store,"test","arabic",lambda r:None,lambda r:("","Neutral"),1)
        process(store,"test","arabic",lambda r:None,lambda r:("OK","Neutral"),1)
        self.assertTrue(any("/batches/" in k for k in store.objects))

    def test_capped_jobs_rotate_sources(self):
        store=Store()
        for source in ("bbc","nyt","guardian"):
            rows=[{"url":source+str(i)} for i in range(4)]
            store.objects[f"raw/english/{source}/news.json"]=json.dumps(rows).encode()
        for _ in range(3):
            process(store,"test","english",lambda r:None,lambda r:("Story","Neutral"),1)
        self.assertEqual(json.loads(store.objects["processed/english/progress.json"])["urls"],
                         ["bbc0","guardian0","nyt0"])

    def test_diagram(self):
        cells=ET.parse(ROOT/"architecture/Mokhber.drawio").findall(".//mxCell")
        self.assertGreaterEqual(sum(c.get("edge")=="1" for c in cells),20)
        self.assertGreaterEqual(sum("image/png" in c.get("style","") for c in cells),20)


class Downloads(unittest.TestCase):
    def test_fields(self):
        row=("=formula","خبر","Science","Neutral",None,"BBC","https://example.com")
        data=json.loads(exports.encode("json",[row]))[0]
        self.assertEqual(data["summary"],"خبر")
        self.assertNotIn("full_text",data)
        self.assertIn("'=formula",exports.encode("csv",[row]).decode("utf-8-sig"))

    def request(self,token="",ids="1"):
        start=MagicMock()
        result=exports.application({"REQUEST_METHOD":"GET","PATH_INFO":"/exports/json",
            "HTTP_X_AMZN_OIDC_DATA":token,"QUERY_STRING":"ids="+ids},start)
        return start.call_args.args[0],result[0]

    @patch.dict(os.environ,dict(ALB_ARN="edge",CLIENT_ID="app",ISSUER="pool",AWS_REGION="us-east-1",
        RDS_HOST="host",RDS_DB="db",RDS_USER="reader",RDS_PASSWORD="fixture",EXPORT_SOURCES="BBC"))
    @patch.object(exports.psycopg2,"connect")
    def test_listener(self,connect):
        key=ec.generate_private_key(ec.SECP256R1())
        def token(email=True,signer="edge",expiry=120):
            return jwt.encode({"sub":"abc","email_verified":email},key,algorithm="ES256",
                headers={"kid":"id","signer":signer,"client":"app","iss":"pool","exp":int(time.time()+expiry)})
        with patch.object(exports,"public_key",return_value=key.public_key()):
            for invalid in ["", token(False),token(signer="other"),token(expiry=-10)]:
                self.assertEqual(self.request(invalid)[0],"403 Forbidden")
            self.assertEqual(self.request(token(),"bad")[0],"400 Bad Request")
            with patch.dict(os.environ,EXPORT_SOURCES=""):
                self.assertEqual(self.request(token())[0],"403 Forbidden")
            connect.assert_not_called()
            self.assertEqual(self.request(token())[0],"200 OK")
            cursor=connect.return_value.cursor.return_value.__enter__.return_value
            query,params=cursor.execute.call_args.args
            self.assertNotIn("full_text",query)
            self.assertEqual(params,([1],["BBC"]))

