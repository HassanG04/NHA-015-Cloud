"""Offline scope checks for the disposable zonal trial, independent of AWS credentials."""
import ipaddress
import hashlib
import json
import unittest
from sandbox.zone_trial import build, HERE, A, B


class DrillScope(unittest.TestCase):
    def setUp(self):
        self.template = build({key: key.lower() for key in ("Network", "TableA", "TableB", "EdgeTable")})
        self.resources = self.template["Resources"]

    def test_dedicated_subnets(self):
        def networks(resources):
            return [ipaddress.ip_network(v["Properties"]["CidrBlock"]) for v in resources.values()
                    if v["Type"]=="AWS::EC2::Subnet"]
        trial = networks(self.resources)
        original = networks(json.loads((HERE / "cloud-foundations.json").read_text())["Resources"])
        self.assertEqual(len(set(trial)), 6)
        self.assertFalse(any(x.overlaps(y) for x in trial for y in original))
        self.assertFalse(any(v["Type"]=="AWS::EC2::NetworkAclEntry" for v in self.resources.values()))

    def test_host_scope(self):
        instances = {k:v["Properties"] for k,v in self.resources.items() if v["Type"]=="AWS::EC2::Instance"}
        self.assertEqual(set(instances), {"PostgresA","PostgresB","TrialWeb"})
        self.assertEqual(instances["PostgresA"]["PrivateIpAddress"], A)
        self.assertEqual(instances["PostgresB"]["PrivateIpAddress"], B)
        self.assertEqual(instances["TrialWeb"]["SubnetId"]["Ref"], "PrivateA")
        self.assertFalse(any("AutoScaling" in v["Type"] for v in self.resources.values()))
        for original in ("10.20.20.10","10.20.21.10"):
            self.assertNotIn(original, json.dumps(self.template))

    def test_no_forced_promotion(self):
        script = (HERE/"zone_proof.py").read_text()
        for action in ("pg_promote(", "run.promote(", "start mokhber-recovery", "start_instances("):
            self.assertNotIn(action, script)
        self.assertIn("finally:\n        restore()", script)
        self.assertIn("InstanceIds=[a,w]", script)

    def test_archived_trial_matches_cloudshell(self):
        transcript = (HERE / "trial-proof.txt").read_bytes()
        self.assertEqual(len(transcript), 3991)
        self.assertEqual(
            hashlib.sha256(transcript).hexdigest(),
            "4827c8c6d2eaed125aa4abda74f82a7b4956fd7faeb0ea412fde0a1b9b18be9e",
        )
