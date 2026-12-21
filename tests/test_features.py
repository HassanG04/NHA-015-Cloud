import io
import json
import os
import unittest
from unittest.mock import patch, MagicMock
from botocore.exceptions import ClientError
from sandbox import edge, downloads, feed, gemini_local, recover, scores


class Portal(unittest.TestCase):
    def test_signed_origin(self):
        s=edge.template("example.com","123456789012","test",True)["Resources"]
        self.assertEqual(s["Endpoint"]["Properties"]["AuthType"],"AWS_IAM")
        self.assertEqual(s["Access"]["Properties"]["OriginAccessControlConfig"]["SigningBehavior"],"always")
        for key in ("InvokeFunctionUrl","InvokeFunction"):
            self.assertIn("SourceArn",s[key]["Properties"])
        cfg=s["Site"]["Properties"]["DistributionConfig"]
        self.assertEqual(cfg["Origins"][0]["CustomOriginConfig"]["OriginProtocolPolicy"],"https-only")
        self.assertEqual(cfg["DefaultCacheBehavior"]["CachePolicyId"],edge.CACHE_OFF)

    @patch.dict(os.environ,{"BUCKET":"test"})
    @patch.object(downloads.boto3,"client")
    def test_private_exports(self,client):
        s3=client.return_value
        def call(action, code=""):
            return downloads.handler({"rawPath":"/","requestContext":{"http":{"method":"POST"}},
                "headers":{"content-type":"application/json"},"body":json.dumps({"action":action,"code":code})},None)
        self.assertEqual(call("csv")["statusCode"],403)
        s3.head_object.side_effect=ClientError({"Error":{"Code":"404"}},"HeadObject")
        self.assertEqual(call("json","x"*43)["statusCode"],403)
        s3.get_object.assert_not_called()
        code=json.loads(call("join")["body"])["code"]
        self.assertNotIn(code,str(s3.put_object.call_args))
        s3.head_object.side_effect=None
        self.assertEqual(call("login",code)["statusCode"],200)
        self.assertEqual(s3.head_object.call_args.kwargs["Key"],s3.put_object.call_args.kwargs["Key"])
        for fmt in ("json","csv"):
            data=json.dumps([{"full_text":"private body","category":"=formula","source":"bbc"}]*300)
            s3.get_object.return_value={"Body":io.BytesIO(data.encode())}
            result=call(fmt,code)
            self.assertEqual(result["statusCode"],200)
            self.assertNotIn("private body",result["body"])
            self.assertIn("no-store",result["headers"]["cache-control"])
            if fmt=="csv":
                self.assertIn("'=formula",result["body"])
            else:
                self.assertEqual(len(json.loads(result["body"])),250)


class Headlines(unittest.TestCase):
    def test_attribution(self):
        for host,ok in [("www.youm7.com",True),("youm7.com.fake",False),("example.org",False)]:
            item=feed.ET.fromstring(f'<item><source url="https://{host}"/></item>')
            self.assertEqual(feed.publisher_matches(item,"youm7.com"),ok)

    @patch.dict(os.environ,{"GEMINI_API_KEY":"fake-test"})
    @patch.object(gemini_local.urllib.request,"urlopen")
    def test_local_sample(self,send):
        row={"source":"bbc","title":"Headline","url":"https://example.org"}
        with self.assertRaises(ValueError):
            gemini_local.score([row],"gemini-test","xxxx")
        send.assert_not_called()
        result={"candidates":[{"content":{"parts":[{"text":'["Neutral"]'}]}}]}
        send.return_value=io.BytesIO(json.dumps(result).encode())
        data=gemini_local.score([row,row],"gemini-test","test")
        self.assertEqual(scores.validated(data),[{"url":row["url"],"sentiment":"Neutral"}])
        self.assertNotIn("fake-test",str(data))
        with self.assertRaises(ValueError):
            scores.validated([dict(row,sentiment="Neutral")])


@patch.dict(os.environ,{"PRIMARY":"i-primary","BUCKET":"bucket"})
class Failover(unittest.TestCase):
    @patch.object(recover,"owner",return_value="i-primary")
    @patch.object(recover,"stopped",return_value=False)
    @patch.object(recover,"query",return_value="t")
    def test_network_outage_alone_never_promotes(self,query,stopped,owner):
        self.assertEqual(recover.recover(),"no verified stop")
        self.assertEqual(query.call_count,1)

    @patch.object(recover.time,"sleep")
    @patch.object(recover.subprocess,"run")
    @patch.object(recover,"owner",side_effect=["i-primary","standby"])
    @patch.object(recover,"stopped",side_effect=[True,True,False])
    @patch.object(recover,"query",return_value="t")
    def test_restart_race_aborts(self,query,stopped,owner,run,sleep):
        with self.assertRaises(RuntimeError):
            recover.recover()
        self.assertFalse(any("pg_promote" in str(c) for c in query.call_args_list))

    @patch.object(recover.time,"sleep")
    @patch.object(recover.subprocess,"run")
    @patch.object(recover,"owner",side_effect=["i-primary","standby"])
    @patch.object(recover,"stopped",return_value=True)
    @patch.object(recover,"query",side_effect=["t","t","t","t","f"])
    def test_stopped_and_fenced(self,query,stopped,owner,run,sleep):
        self.assertIn("promoted",recover.recover())
        self.assertEqual(stopped.call_count,3)
        self.assertIn("pg_promote",str(query.call_args_list[-2]))
        self.assertIn("news-import.service",str(run.call_args))

