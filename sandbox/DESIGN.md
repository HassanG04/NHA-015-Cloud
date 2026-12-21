# Mokhber on AWS | Design decisions and failure analysis

Mokhber lets readers compare Arabic and English headlines across six publishers. Researchers can register to download recent, structured metadata for analysis. A reader can find the original article through its link. The sandbox stores headline metadata and leaves article bodies with their publishers.

[One-page map](../architecture/Cloud-Foundations.pdf) · [Edit in draw.io](../architecture/Cloud-Foundations.drawio) · [Slides](../presentation/Mokhber-AWS.pdf) · [Notes and sources](../presentation/Mokhber-AWS.pptx) · [Deployment guide](README.md)

## Follow a request

1. A reader opens the HTTPS dashboard through CloudFront. The internet gateway connects the public load balancer to the internet. Its Edge security group accepts HTTP on port 80, including direct requests. Keep credentials off this origin.
2. The Application Load Balancer (ALB) sends the session to a healthy Streamlit target over port 8501. Only the Edge group can enter the Web group on this port. WebSockets keep a session on its current server. A lost connection can require a reload.
3. On a cache miss, the web host opens a TLS connection to PostgreSQL on port 5432. New connections try A first and can fall back to B. The database group accepts this port only from the web group and database peers. Responses return through the same path.
4. A download follows a separate HTTPS route. CloudFront signs the origin request. Lambda checks the member code against its hash in private S3 and reads the latest processed index. A valid code returns up to 250 records in CSV or JSON. Invalid or missing codes received HTTP 403 in the [lab checks](EVIDENCE.md).

The [template](stack.py) defines the network and scaling rules. The [edge configuration](edge.py) defines both CloudFront sites. Slide 2 uses an [original product screenshot](../media/dashboard_output_2.png). Slides 3–4 and 8 show the actual lab design.

## Why these choices fit the course

| Decision | What it buys us | Cost or alternative |
|---|---|---|
| One VPC, two zones and six subnets | Each zone has a public edge, a private web tier and a separate private database tier. Security groups limit inbound paths. | A single zone would be simpler but would lose both web and data access in one outage. |
| CloudFront and ALB | A default HTTPS hostname works without a domain. Application health checks and sticky sessions fit Streamlit. | The ALB origin remains public over HTTP. A permanent service should secure the origin and restrict direct traffic. |
| EC2 Auto Scaling and t3.small | The lab permits burstable EC2 hosts. Two web hosts provide a baseline across zones. Four leave room for two databases within the shared quota. | Fargate would reduce host maintenance. The course environment restricts the original stack. Burstable hosts need CPU credit monitoring. |
| CloudWatch and target tracking | 25 requests per target per minute makes a short exercise practical. 55% average CPU allows headroom for heavier interactive sessions. Either policy can request expansion and both must allow contraction. | These are demonstration settings. Measure sustained sessions, CPU and latency before tuning. The 300-second warmup affects scaling decisions. A separate 900-second health grace period protects bootstrapping. |
| One NAT gateway per zone | Private hosts can get updates and the writer can fetch feeds without depending on the other zone's NAT gateway. | A single NAT would cut fixed costs but create a shared dependency. |
| S3 and a gateway endpoint | Server replacement leaves feed JSON, the processed index, member hashes and the writer ownership record intact. Private routes avoid NAT charges for S3. | The endpoint only serves S3. Lab cleanup can erase the bucket. S3 files alone cannot restore PostgreSQL. |
| PostgreSQL 15 on two EC2 instances | SQL filters by date and enforces unique article URLs. An independent 20 GiB gp2 root disk in each zone holds a database copy. Synchronous replay protects acknowledged transactions while the pair is healthy. | DynamoDB would need a different query design. The lab blocks Multi-AZ RDS, so the team owns updates, failover and rebuilding. The small root disks disappear on termination. |
| Writer-side timer every 15 minutes | Seven RSS feeds supply up to 140 items per run. The writer archives JSON, ignores duplicate URLs and publishes the latest index after commit. | Shorter intervals poll publishers more often. A timer saves a separate worker but pauses when the writer fails. Optional local Gemini scoring stays outside the lab. |
| Separate CloudFront and Lambda download site | A signed origin and disabled caching keep member responses separate. Occasional downloads need no always-on second web fleet. | The session code is a bearer credential. Production needs revocation, stronger identity checks and rate limits. |
| CloudShell, CloudFormation, IAM and Systems Manager | Templates rebuild temporary infrastructure. The lab role permits checks inside private hosts without inbound SSH. | The shared instance profile grants broader access than dedicated roles. Use separate least-privilege roles outside the sandbox. |

## Three failure scenarios

### Peak hour and loss of zone A | slides 15–18

**Model.** At 100 requests/minute with an even split over four hosts, each serves 25. Losing two hosts raises that average to 50 immediately after rerouting. New sessions use healthy targets in B. Existing connections can drop. Auto Scaling attempts replacements, subject to capacity, grace periods and quotas. The surviving NAT and S3 endpoint routes remain useful. The member site can serve the last published index while imports pause, assuming the regional services remain available.

New database connections can try B. The recovery monitor requires positive confirmation that A stopped. If EC2 cannot confirm this, leave B read-only to avoid two writers. If B alone fails, the writer in A can still serve reads but synchronous commits may wait for standby replay.

**Observed.** The [separate trial](ZONE-DRILL.md) isolated all three A subnets and stopped both A instances. The B host combined the web service and standby. Promotion occurred 134 seconds after isolation. A fresh session saw both markers at 153 seconds. A new dashboard session rendered 50 cards at 161 seconds. The [transcript](trial-proof.txt) records restoration of all three network ACL associations at 162 seconds. This tested a three-host copy with fixed capacity and a direct test ALB. It cannot establish peak performance, uninterrupted sessions, a guaranteed recovery time or survival of a regional control-plane outage.

### Traffic grows tenfold in minutes | slides 10–11

**Observed.** The [325-request exercise](EVIDENCE.md) caused the fleet to grow from two to three, then return to two. Three healthy servers passed database checks.

**Model.** Assume equal distribution. Required hosts at the policy target equal requests per minute divided by 25, rounded up.

| Stage | Requests/min | Healthy web hosts | Average per host/min |
|---|---:|---:|---:|
| Baseline | 50 | 2 | 25 |
| Spike before new capacity | 500 | 2 | 250 |
| Lab maximum | 500 | 4 | 125 |
| Hypothetical capacity at target | 500 | 20 | 25 |

At four hosts the average is five times the policy target. This target does not measure maximum throughput. Alarm evaluation, startup and health checks delay relief. Sticky WebSocket sessions can skew the averages. The existing five-minute dashboard cache reduces repeat reads. Watch latency, errors, healthy targets, CPU credits and database connections. If overloaded, limit new sessions and defer expensive work. The [existing connection pool](../Streamlit/database/connection.py) allows three regular and two overflow connections per engine. Four single-engine web hosts could therefore use up to 20 database connections. Before raising quotas, benchmark realistic sessions and check the total connection budget. Additional throttling and a larger fleet are proposals outside the lab.

### Database disk failure | slides 13–14

**Model.** Trace the two EBS disks on the map. If the writer disk fails, pause ingestion. Retry reads on the surviving standby. A stalled disk may leave PostgreSQL accepting connections, so the operator may have to intervene. A disk error alone does not authorize promotion.

1. Stop the old writer instance and verify its identity and stopped state. If its state is ambiguous, keep the standby read-only. Keep the former writer off after promotion.
2. The [recovery monitor](recover.py) checks EC2 again after 20 seconds. It requires the proof row, complete replay of received write-ahead log (WAL) records and no active WAL receiver. It records ownership in S3 and rechecks ownership, the stop and replay before promotion.
3. Confirm a writable role and read back a committed marker in a fresh connection. Check the next import and the published index. Only one database remains until a replacement standby is synchronized on a healthy disk. The lab runbook uses a fresh deployment to restore the pair.
4. A standby disk failure can block synchronous writes. Restore the replica before relying on imports. For corruption or accidental deletion, a durable design also needs independent base backups, continuous WAL archiving and tested point-in-time recovery. The sandbox has no such backup chain.

**Observed.** The [service drill](DRILLS.md) read 143 rows on the standby while the primary service was stopped. The [isolation trial](ZONE-DRILL.md) separately proved promotion after an instance stop. Neither drill destroyed an EBS disk.

## Budget decision | slide 9

Using the [public-rate worksheet](README.md#cost-and-shutdown), the modeled fixed charges for three hours are $0.682 with four instances or $0.824 with six. For N instances the estimate is `3 × (N × 0.0209 + 2 × 0.045 + 4 × 0.005 + 0.0225 + N × 20 × 0.10 / 720)` in USD. The four public addresses assume two NAT and two ALB addresses. The storage example uses a 30-day month.

At 8,760 hours the base estimate is about $1,990. With a $100 annual planning limit, 100 baseline demonstrations would use about $68 before variable charges. The remaining $32 would be a buffer, not a verified account balance. Save the evidence and shut down after each session. Check actual usage separately, including transfer, processing, ALB capacity, storage requests, CloudFront, Lambda, monitoring, CPU credits, taxes and billing increments.

**Technical references.** [AWS target tracking](https://docs.aws.amazon.com/autoscaling/ec2/userguide/as-scaling-target-tracking.html) · [AWS zone failure scenarios](https://docs.aws.amazon.com/fis/latest/userguide/az-availability-scenario.html) · [PostgreSQL failover](https://www.postgresql.org/docs/15/warm-standby-failover.html) · [PostgreSQL continuous archiving](https://www.postgresql.org/docs/15/continuous-archiving.html)
