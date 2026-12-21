import ast
import sqlite3
import xml.etree.ElementTree as ET
import io
import json
import tarfile
import unittest
from pathlib import Path
from sandbox.stack import template

BASE = Path(__file__).resolve().parents[1]

class CloudFoundations(unittest.TestCase):
    def assert_packaged_text(self, archive, name, path):
        # The verified CloudShell bundle can contain Windows checkout line endings.
        packaged = archive.extractfile(name).read().decode("utf-8")
        self.assertEqual(packaged.replace("\r\n", "\n"), path.read_text(encoding="utf-8"), name)

    def setUp(self):
        self.stack=template()
        self.r=self.stack["Resources"]

    def props(self,name):
        return self.r[name]["Properties"]

    def test_stack_and_bundle_match(self):
        self.assertEqual(self.stack,json.loads((BASE/"sandbox/cloud-foundations.json").read_text()))
        with tarfile.open(BASE/"sandbox/mokhber-lab.tar.gz") as tar:
            for script in ["run.py","check.py","smoke.py"]:
                self.assert_packaged_text(tar, "mokhber/"+script, BASE/"sandbox"/script)
            self.assertEqual(json.load(tar.extractfile("mokhber/cloud-foundations.json")), self.stack)
            app=tar.extractfile("mokhber/app.tar.gz").read()
            with tarfile.open(fileobj=io.BytesIO(app)) as contents:
                self.assertIn("Streamlit/app.py",contents.getnames())
                for name in contents.getnames():
                    self.assertTrue(name.endswith((".py",".txt")))
                    self.assertNotIn("..",name)
                    path=BASE/"sandbox"/name if name=="feed.py" else BASE/name
                    self.assert_packaged_text(contents, name, path)

    def test_sparse_news_projection(self):
        # Exercise the pure query builder without installing Streamlit or opening a network connection.
        path=BASE/"Streamlit/database/queries.py"
        module=ast.parse(path.read_text(encoding="utf-8"))
        module.body=[f for f in module.body if isinstance(f,ast.FunctionDef) and f.name=="build_headlines_sql"]
        scope={}
        exec(compile(module,str(path),"exec"),scope)
        query,_=scope["build_headlines_sql"]("news",{"id","title"})
        with sqlite3.connect(":memory:") as db:
            db.row_factory=sqlite3.Row
            db.execute("CREATE TABLE news(id INTEGER PRIMARY KEY, title TEXT)")
            db.execute("INSERT INTO news VALUES(1,'headline')")
            result=db.execute(query).fetchone()
            self.assertEqual(result["title"],"headline")
            self.assertIsNone(result["embedding"])

    def test_sandbox_diagram(self):
        diagram=ET.parse(BASE/"architecture/Cloud-Foundations.drawio")
        self.assertEqual(len(diagram.findall("diagram")),1)
        cells=diagram.findall(".//mxCell")
        self.assertGreaterEqual(sum(c.get("edge")=="1" for c in cells),20)
        self.assertGreaterEqual(sum("image/png" in c.get("style","") for c in cells),15)
        for label in ["25 req/min per host","or 55% CPU","Synchronous","Amazon S3","EC2 Auto Scaling"]:
            self.assertIn(label,[c.get("value") for c in cells])

    def test_diagram_covers_both_zones(self):
        cells=ET.parse(BASE/"architecture/Cloud-Foundations.drawio").findall(".//mxCell")
        labels=[c.get("value","") for c in cells]
        self.assertEqual(labels.count("20 GiB gp2   •   independent root disk"),2)
        for rule in ("Edge SG   •   public HTTP 80", "Web SG   •   Edge only on 8501", "Db SG   /   Web + Db peers   /   TLS 5432"):
            self.assertTrue(any(rule in label for label in labels),rule)
        # Match arrow endpoints to the editable groups so layout changes do not break the test.
        by_id={c.get("id"):c for c in cells}
        def bounds(label):
            group=next(c.get("parent") for c in cells if c.get("value")==label)
            geom=by_id[group].find("mxGeometry")
            x,y,w,h=(int(geom.get(k)) for k in ("x","y","width","height"))
            return lambda p: x<=int(p.get("x"))<=x+w and y<=int(p.get("y"))<=y+h
        edges=[(c.find(".//mxPoint[@as='sourcePoint']"),c.find(".//mxPoint[@as='targetPoint']"))
               for c in cells if c.get("edge")=="1"]
        for zone in "AB":
            for src,dst in [("EC2 Auto Scaling","Streamlit on EC2  /  "+zone),
                            ("PostgreSQL 15  /  "+zone,"Amazon EBS  /  "+zone)]:
                start,end=bounds(src),bounds(dst)
                self.assertTrue(any(start(a) and end(b) for a,b in edges),(src,dst))

    def test_private_compute(self):
        self.assertEqual(6,sum(r["Type"]=="AWS::EC2::Subnet" for r in self.r.values()))
        for zone in "AB":
            for tier in ("Private","Data"):
                self.assertFalse(self.props(tier+zone)["MapPublicIpOnLaunch"])
                self.assertEqual(self.props(tier+zone)["AvailabilityZone"],{"Ref":"Zone"+zone})
            self.assertEqual(self.props("Outbound"+zone)["NatGatewayId"],{"Ref":"Nat"+zone})
        launch=self.props("Launch")["LaunchTemplateData"]
        self.assertFalse(launch["NetworkInterfaces"][0]["AssociatePublicIpAddress"])
        self.assertEqual(launch["IamInstanceProfile"]["Name"],"LabInstanceProfile")
        self.assertEqual(self.props("App")["SourceSecurityGroupId"],{"Ref":"Edge"})
        self.assertEqual(self.props("Read")["SourceSecurityGroupId"],{"Ref":"Web"})

    def test_capacity(self):
        group=self.props("Fleet")
        self.assertEqual(("2","4"),(group["MinSize"],group["MaxSize"]))
        self.assertEqual(group["VPCZoneIdentifier"],[{"Ref":"PrivateA"},{"Ref":"PrivateB"}])
        self.assertEqual(self.props("Growth")["TargetTrackingConfiguration"]["TargetValue"],55)
        self.assertEqual(self.props("Growth")["AutoScalingGroupName"],{"Ref":"Fleet"})
        traffic=self.props("Traffic")["TargetTrackingConfiguration"]
        self.assertEqual(traffic["TargetValue"],25)
        self.assertEqual(traffic["PredefinedMetricSpecification"],{
            "PredefinedMetricType":"ALBRequestCountPerTarget",
            "ResourceLabel":{"Fn::Join":["/",[{"Fn::GetAtt":["LoadBalancer","LoadBalancerFullName"]},
                                                  {"Fn::GetAtt":["Targets","TargetGroupFullName"]}]]}})
        self.assertEqual(self.props("Traffic")["AutoScalingGroupName"],{"Ref":"Fleet"})

    def test_database(self):
        for zone,role in [("A","primary"),("B","standby")]:
            pg=self.props("Postgres"+zone)
            self.assertEqual(pg["SubnetId"],{"Ref":"Data"+zone})
            self.assertEqual(pg["BlockDeviceMappings"][0]["Ebs"]["VolumeType"],"gp2")
            script=pg["UserData"]["Fn::Base64"]["Fn::Join"][1][-1]
            self.assertIn("role="+role,script)
            self.assertIn("synchronous_commit=remote_apply",script)
            self.assertIn("pg_basebackup",script)
            self.assertLess(len(script.encode()),16200)

    def test_files(self):
        self.assertEqual(len(self.props("StoragePath")["RouteTableIds"]),2)
        self.assertIn("s3://",(BASE/"sandbox/feed.py").read_text())
        self.assertFalse(any(r["Type"].startswith(("AWS::RDS::","AWS::IAM::","AWS::ECS::")) for r in self.r.values()))

