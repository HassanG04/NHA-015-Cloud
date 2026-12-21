# Automatic PostgreSQL promotion during a zonal failure simulation

AWS Academy Cloud Foundations, us-east-1, 21 December 2026. All times are UTC.

**Result.** With all three test subnets in us-east-1a isolated and both test instances there stopped, the standby in us-east-1b automatically became writable. A fresh database session confirmed both the pre-failure and post-promotion markers. A new Streamlit session through the test load balancer rendered 50 headline cards before network restoration.

[Complete transcript](trial-proof.txt) · [Stack builder](zone_trial.py) · [Verification script](zone_proof.py) · [Recovery logic](recover.py)

| UTC | Elapsed from confirmed isolation | Direct observation |
|---|---:|---|
| 12:12:48 | −8 s | Both targets healthy. Standby in recovery, replication streaming and synchronous. |
| 12:12:52 | −4 s | Standby returned the newly committed trial-before marker. |
| 12:12:56 | 0 s | All three subnet associations pointed to a deny-only network ACL. The test requested both instance stops. |
| 12:13:17 | 21 s | Web instance stopped, old writer stopping. Targets unused and healthy. |
| 12:14:09 | 73 s | First poll showing both stopped. The survivor remained running. |
| 12:15:10 | 134 s | Recovery service journal recorded automatic promotion. |
| 12:15:14 | 138 s | Import finished and reported 140 items processed across six publishers. |
| 12:15:29 | 153 s | A separate local PostgreSQL session on the new writer returned trial-before and trial-after. |
| 12:15:37 | 161 s | First post-promotion dashboard probe rendered 50 of 108 articles in the date filter. Both instances remained stopped, with 3/3 subnets still isolated. |
| 12:15:38 | 162 s | All three original ACL associations verified restored. |

The journal time records completion of the recovery service's promotion step. The script observed S3 ownership changing at 12:15:11. The SQL result `f|off|141` means PostgreSQL was out of recovery, this transaction was writable and the test database held 141 news rows. The post-promotion insert used the separate proof table. The marker readback checks committed data across sessions. It does not prove full data equality, continuous availability or a guaranteed recovery time.

## Scope and limits

The test stack was `mokhber-az-drill`. It used its own six subnets, three private EC2 instances, security groups, load balancer and bucket. It shared the original VPC, route tables and NAT gateways. Both zone A hosts stopped. Zone B combined Streamlit with the standby to fit the remaining instance allowance. The test used fixed hosts and the test ALB directly. It did not run through the original CloudFront distribution. No monitoring command invoked promotion. The recovery service ran on its timer, using the same release logic with the trial writer IP changed to 10.20.40.10.

The lab denied `fis:ListExperimentTemplates` by service control policy. [AWS describes additional power-interruption symptoms](https://docs.aws.amazon.com/fis/latest/userguide/az-availability-scenario.html) such as unavailable storage and blocked launches. We exercised subnet isolation and stopped compute. Other infrastructure in the zone continued operating. With an unavailable EC2 control plane or an ambiguous instance state, promotion could remain blocked. The trial leaves one writable database and requires a new replica before a second failure. Keep the old writer stopped.

The watchdog confirmed the original rules again at 12:19:09. A separate original-stack check saw two healthy targets, 149 news rows on each database, synchronous replication and a fresh render of 50 of 111 filtered articles. AWS subsequently confirmed deletion of the temporary stack and its 13 test bucket objects and bucket. The original stack reported UPDATE_COMPLETE.

## Evidence integrity

The transcript was transcribed from CloudShell and checked byte for byte by comparing its SHA-256 and 3,991-byte length with the original trial-proof.log. Preserve LF endings and whitespace. The following are the CloudShell SHA-256 values.

```text
4827c8c6d2eaed125aa4abda74f82a7b4956fd7faeb0ea412fde0a1b9b18be9e  trial-proof.txt
f7f73a47ab347440a08447ad130eeb23b77efd08598ed690432a7b0979403a1b  zone_proof.py
c2f4198f8ddb34fd8658b99dee6e6c03684fcf8db59d25349585dfdd4ee57166  zone_trial.py
```

## Reproduction in a fresh temporary AWS Academy environment

Use only an authorized lab. First complete the [original deployment](README.md), including both edge stacks. Require three free instance slots, the same zone pair and unused 10.20.30/31, 40/41 and 50/51 third-octet subnet pairs within the original VPC. Run in a separate copy of the extracted release directory, with both trial scripts uploaded to your CloudShell home. Changing the writer IP in the original release directory would break its checks.

```bash
mkdir ~/aztrial && cp *.py app.tar.gz cloud-foundations.json ~/zone_trial.py ~/zone_proof.py ~/aztrial/ && cd ~/aztrial
sed -i 's/10\.20\.20\.10/10.20.40.10/g' recover.py
python3 zone_trial.py launch
aws cloudformation wait stack-create-complete --stack-name mokhber-az-drill
python3 zone_trial.py status
```

Wait for synchronous replication, both web targets healthy and a feed snapshot. Then run the following in the trial directory.

```bash
python3 -u zone_trial.py setup
python3 -u zone_proof.py preflight
```

The next step blocks the three trial subnets and stops the two trial instances in zone A. Run once only after preflight succeeds. Keep the terminal connected. The script attempts restoration in a finally block. This additional watchdog repeats the restoration check.

```bash
(sleep 390; if [ -e original-acls.json ]; then python3 zone_proof.py restore; fi) > trial-watchdog.log 2>&1 &
set -o pipefail
python3 -u zone_proof.py drill 2>&1 | tee trial-proof.log
sha256sum trial-proof.log
```

Verify the three original ACL associations. If interrupted, run `python3 zone_proof.py restore` from the same trial directory. Keep the old trial writer offline. Save the new log separately. Remove only the temporary trial stack and its dedicated test bucket after preserving the evidence. The original stack and evidence files are independent.
