# Mokhber on AWS Academy Cloud Foundations

Read the [design decisions and failure analysis](DESIGN.md) for the request path, alternatives, cost assumptions and the distinction between live drills and modeled failures.

[Presentation PDF](../presentation/Mokhber-AWS.pdf) · [PowerPoint with notes](../presentation/Mokhber-AWS.pptx) · [Service drills](DRILLS.md) · [Zonal drill and automatic promotion](ZONE-DRILL.md) · [Verified log](trial-proof.txt)

Use the [evidence pack](../Mokhber-AWS-evidence.zip) for the extra drill scripts and the original release. The CloudShell deployment archive alone excludes those scripts. Run the zonal drill only in a separate trial directory and stack. The test stops both trial instances in zone A and leaves a single writer in zone B.

[Editable draw.io diagram](../architecture/Cloud-Foundations.drawio) · [Printable PDF](../architecture/Cloud-Foundations.pdf) · [CloudShell package](mokhber-lab.tar.gz) · [Deployment evidence](EVIDENCE.md)

![Request routing, ingestion, scaling and database recovery](../architecture/Cloud-Foundations.png)

## What the course environment supports

Open the Cloud Foundations sandbox from [AWS Academy](https://awsacademy.instructure.com/courses) in **us-east-1**. The course instructions limit the session to three hours and warn that resources and data are removed when it ends. Check your course budget separately. Save the diagram, source code and demonstration evidence outside the sandbox. Each new deployment gets a new load balancer address and starts with fresh news.

The course restricts IAM changes, does not support the original Fargate stack and disallows Multi-AZ RDS. This version uses an existing LabInstanceProfile with EC2, Auto Scaling, Application Load Balancing, VPC, S3, CloudFormation, CloudWatch, Systems Manager, CloudFront and Lambda. It has its own VPC, database and bucket. It does not touch the original platform.

| Requirement | Implementation | What to show |
|---|---|---|
| Two Availability Zones | Two public subnets for the load balancer and zonal NAT gateways. Each zone also has a private web subnet and a private database subnet. | Two healthy targets in different zones and a database in each. |
| Automatic scaling | 2–4 t3.small web servers. Target tracking at 25 requests per target per minute or 55% average CPU. | Auto Scaling activity and the alarm that changed desired capacity. |
| Database survives a failure | PostgreSQL 15 writer and hot standby use synchronous WAL replay. New read connections try both addresses. | The drill reads the same proof row with the primary stopped and checks recovery. |
| External files | The deployment archive and timestamped RSS JSON files live in a private S3 bucket accessed via a gateway endpoint. | S3 prefix `raw/feeds/` and all four public access blocks. |
| Private servers | Web and database instances have no public IP or inbound SSH. Only the load balancer receives public traffic. | Check the instance addresses, subnet routes and security groups. |

## Deploy a fresh session

1. Start the sandbox and open the AWS console. Use CloudShell in N. Virginia. The script expects the course profile and up to nine instances. It refuses to start if more than three are already pending or running, reserving space for two databases and four web servers.
2. In CloudShell choose **Actions → Upload file** and select **mokhber-lab.tar.gz**. There is no need to upload credentials or the full repository. Wait for the success message.
3. In a fresh CloudShell home directory run the following commands.

```bash
mkdir -p ~/release
tar -xzf ~/mokhber-lab.tar.gz -C ~/release
cd ~/release/mokhber
python3 -u run.py deploy
python3 run.py status
```

Repeat the status command during startup. The script validates the template, selects the first two available zones and an Amazon Linux 2023 image, creates an account-specific bucket and submits **mokhber-sandbox**. An existing stack is left alone. CloudFormation can finish before software installation. Wait for **two healthy targets**, a snapshot, and the primary and standby reports `synchronous` and `replicated`. The S3 reports record bootstrap milestones. Use the live checks below for current health.

Open the exact HTTP URL from the status output. The load balancer forwards requests and WebSockets to Streamlit on port 8501, with sticky sessions. PostgreSQL on port 5432 accepts encrypted connections from the web group and replication traffic between database servers. The dashboard reader has SELECT access to the news and proof tables. A failed server can interrupt a WebSocket session, so reload if necessary.

## Enable both HTTPS sites and recovery

After the base stack and database pair are healthy, create the two additional stacks once in the same directory.

```bash
python3 edge.py viewer
python3 edge.py downloads
python3 edge.py status
```

Wait for **both** stacks to reach CREATE_COMPLETE. Repeat the status command to obtain the session-specific URLs. Then run the following commands.

```bash
python3 -u upgrade.py
python3 library_check.py
```

The upgrade installs the writer guard, starts the standby monitor, refreshes the processed index and rolls the dashboard link out to the existing fleet and new instances. Use the **viewer** HTTPS URL for demonstrations. CloudFront terminates browser TLS and forwards WebSockets to the public HTTP load balancer. The ALB is still directly reachable. Do not enter credentials there. No custom domain is configured.

The **downloads** HTTPS distribution uses a separate [signed Lambda origin](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-lambda.html) with caching disabled. The registration page issues a random 32-byte bearer code. Store the code securely, as anyone holding it can use the account during the session. Only its hash is stored under the private S3 members prefix. Sign-out clears the browser form. It does not revoke the code. Registration is open and anonymous, with no email check. This is suitable for a temporary class demo with public metadata. Production needs separate roles, abuse controls, revocation, persistent identities and a trusted HTTPS origin.

The download check first requires HTTP 403 on missing and incorrect codes. It registers a test account, signs in and reads the two formats without printing the code. Members receive up to 250 recent processed records, including publisher, language, category, publication date, link, sentiment status and collection timestamp. The file excludes raw article bodies and unlicensed article text.

## Demonstrate and verify

```bash
cd ~/release/mokhber
python3 run.py status
python3 check.py
python3 smoke.py
```

The verification script checks both zones, private IPs, both scaling policies, S3 public access blocks, a stored snapshot, replication and an actual query from each healthy web instance. Streamlit can emit benign missing-context warnings outside the web server. The smoke test makes a WebSocket request to the public load balancer from a web node and requires a successful session with rendered headline cards. It uses the installed Streamlit protocol. The smoke test targets the HTTP origin. For browser testing, open the viewer output of the edge status command.

For a controlled read-failover exercise, run **only in this sandbox** when both database hosts are healthy and no import is running.

```bash
python3 -u check.py drill
```

It verifies synchronous replication, schedules a safety restart after 90 seconds, stops only the primary PostgreSQL service, queries the news table through the application connection and restores the service in a finally block. Look for `10.20.21.10 True`, `READ FAILOVER VERIFIED`, a return to `10.20.20.10 False` and `SYNCHRONOUS REPLICATION RESTORED`. This demonstrates recovery of reads from a database service outage. It does not simulate loss of an entire Availability Zone.

For an optional traffic demonstration run this once from the package directory on the idle two-target fleet. It requests only this stack's public home page, roughly once per second for at most 325 requests. The alarm can take several minutes. Monitor the group's Activity tab, then rerun status and check. Do not reconfigure desired capacity manually to demonstrate scaling.

```bash
url=$(python3 -c 'import run; print(run.params(run.stack())["URL"])')
for n in {1..325}; do curl -fsS --max-time 4 "$url/" -o /dev/null || break; sleep 1; done
python3 run.py status
python3 check.py
```

With [two target tracking policies](https://docs.aws.amazon.com/autoscaling/ec2/userguide/as-scaling-target-tracking.html) either policy can request more capacity. Both must permit a reduction. Startup has a 300-second warmup. The low request threshold makes a classroom demo practical. It is not a benchmark for production traffic.

## News and failure handling

The writer runs a systemd timer shortly after setup and every 15 minutes. It collects up to 20 headlines per feed for BBC English and Arabic, The Guardian, The New York Times, Al-Ahram, Gomhuria and Youm7. The last three use publisher-filtered Google News RSS with source host validation. Their links go through Google News. The sandbox does not run the six original full-text scrapers. It archives JSON before inserting rows in a transaction, ignores repeated URLs and leaves earlier articles available if a feed fails. The writer publishes the newest 250 database records to processed/latest.json after commit. The standby importer exits without writing. The dashboard defaults to the past 30 days with 50 cards per page. Use Refresh Data to clear its five-minute cache.

- **Primary unavailable** — A fresh connection tries the standby after the writer fails. An in-flight query may require a refresh. Imports pause. For a short outage, restart PostgreSQL and confirm `streaming|sync` before resuming the demo.
- **Stopped writer instance** — After upgrade, the standby checks EC2 every minute. It requires a stopped original instance, a confirmed proof row, complete received WAL replay and no active WAL receiver. It repeats the EC2 check after 20 seconds, records standby ownership in S3, then rechecks the fence and replay before promoting. The old writer checks that marker on startup and refuses to start if it lost ownership. Do not restart the old writer. Promotion leaves a single writable node. Rebuild the pair in a fresh session to regain redundancy. The monitor never promotes just because a network probe timed out. Terminated instances, a failed control plane, ambiguous state or a complete zone outage may still need operator intervention.
- **Service failure** — systemd restarts a failed PostgreSQL process. A deliberate service stop in the read drill leaves EC2 running and therefore does not trigger promotion. The [PostgreSQL failover guide](https://www.postgresql.org/docs/15/warm-standby-failover.html) explains why the former writer must remain fenced.
- **Standby unavailable** — Reads can continue on the writer. Synchronous commits wait for replay. Restore the standby before expecting new imports to commit. A replica does not protect against accidental logical deletion.
- **Provisioning failures** — Check CloudFormation Events and the reported bootstrap step. Use Systems Manager on the affected instance to check `systemctl status mokhber`, `systemctl list-timers news-import.timer` or `journalctl -u news-import.service -n 20`. Never display the environment file, password objects or private keys.

## Cost and shutdown

Illustrative public prices for a three-hour exercise, before credits. This is a planning estimate using AWS example rates, not an account balance or bill.

| Component | Baseline assumption | Three hours |
|---|---|---:|
| [EC2](https://aws.amazon.com/ec2/instance-types/t3/) | 4 Linux t3.small × $0.0209/hour | $0.251 |
| [NAT](https://aws.amazon.com/vpc/pricing/) | 2 × $0.045/hour | $0.270 |
| [Public IPv4](https://aws.amazon.com/vpc/pricing/) | 4 × $0.005/hour, two NAT and two ALB addresses | $0.060 |
| [Load balancer](https://aws.amazon.com/elasticloadbalancing/pricing/) | 1 × $0.0225/hour | $0.068 |
| [gp2 disks](https://aws.amazon.com/ebs/pricing/) | 80 GB × $0.10 per GB-month over 720 hours | $0.033 |

Allow about **$0.68 for three hours** at base capacity or **$0.82** with six instances for the full three hours, before NAT data processing, transfer, load balancer capacity, S3, CloudFront requests and transfer, Lambda invocations, alarms, extra CPU credits, taxes and rounding. The baseline alone would be roughly $1,990 a year at 8,760 hours. A $100 annual limit cannot support this stack continuously at public prices.

After saving evidence, use **End Lab** when ready to discard the environment. This affects everything in the sandbox. To stop only this project's compute and networking sooner, delete the `mokhber-downloads` and `mokhber-viewer` stacks first, then the `mokhber-sandbox` stack in CloudFormation after checking the name and backing up needed data. The database volumes are deleted with the servers. The separate project bucket remains until removed or the lab resets. Never share its `private/` prefix. The package and diagram stay on your own computer.

## Scope and reproducibility

The service only lasts for the Academy session. Shared roles, temporary passwords in private S3, self-signed PostgreSQL TLS without server identity verification and the lack of independent backups limit its use to classroom data. The separate [full design](../AWS-LAB.md) targets an unrestricted account.

### Optional local Gemini sample

The release leaves rows marked Unscored until a real model returns valid labels. It does not put a Google API key in AWS. No automatic paid fallback is configured.

1. In CloudShell run `python3 scores.py sample` and download `~/sample.json` using Actions. Use a recent snapshot with public headlines only.
2. On your computer verify the selected project's **Free Tier** in [AI Studio](https://aistudio.google.com/projects) and choose a model with free input and output on the [pricing page](https://ai.google.dev/gemini-api/docs/pricing). Skip this step entirely if eligibility is uncertain. Configure GEMINI_API_KEY locally. The suffix check helps catch mistakes and cannot establish the billing tier itself.
3. From the repository root run `python sandbox/gemini_local.py sample.json --model MODEL_ID --verified-free-key-suffix LAST_FOUR` with the model and four-character key suffix replaced. This sends one batch containing one headline per publisher, at most six, using the [Gemini API](https://ai.google.dev/api/generate-content). It neither schedules recurring calls nor sends the key to the sandbox.
4. Upload only `scores.json` to the CloudShell home directory. From the extracted deployment directory run `python3 scores.py apply` and refresh the dashboard. The bridge updates matching URLs and republishes the metadata index. This is a bounded sentiment demo, not continuous summarization.

To rebuild locally after edits, run `python sandbox/package.py` from the repository root. This regenerates both archives and the CloudFormation template. Upload only the outer archive in a fresh lab. To redraw from the [AWS architecture icon package](https://aws.amazon.com/architecture/icons/), install Pillow, use Arial fonts and run `python architecture/sandbox.py path/to/icons.zip`. The existing draw.io file already embeds its icons.

