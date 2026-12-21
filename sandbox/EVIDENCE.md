# Mokhber deployment evidence

**Later live test** — [Zonal isolation and automatic promotion](ZONE-DRILL.md) records a separate three-instance trial. The monitor promoted the standby 134 seconds after isolation. The [CloudShell log](trial-proof.txt) shows both markers, the fresh dashboard response and restoration of the original network ACLs. The earlier sections below describe the original stack.

**21 December 2026 · AWS Academy Cloud Foundations · us-east-1 · mokhber-sandbox**

These observations describe a temporary live session. The [runbook](README.md) reproduces the checks. The [single-page diagram](../architecture/Cloud-Foundations.pdf) shows the deployed topology. No AWS keys or database secrets are needed to read this report.

## Infrastructure

CloudFormation reached UPDATE_COMPLETE. The CloudShell copy of the release passed its SHA-256 check and its template compared equal to the running stack's template. The template contains two private database subnets and two private application subnets. Each zone has a public subnet with its own NAT gateway. Both private route tables include the S3 gateway endpoint.

| Role at baseline | Zone | Private IP | Public IP |
|---|---|---|---|
| Healthy Streamlit target | us-east-1a | 10.20.10.114 | None |
| Healthy Streamlit target | us-east-1b | 10.20.11.144 | None |
| PostgreSQL writer | us-east-1a | 10.20.20.10 | None |
| PostgreSQL hot standby | us-east-1b | 10.20.21.10 | None |

## Live requests and storage

- The public load balancer returned HTTP 200 and `ok` on `/_stcore/health` from CloudShell. A WebSocket session through the load balancer completed with **50 headline cards from 59 in the default date filter**. Streamlit AppTest on each original server independently returned the same caption with no error or exception. The browser initially blocked the HTTP preview. The later HTTPS browser test is documented below.
- The first ingestion stored 60 distinct rows, split evenly between BBC English, BBC Arabic and Guardian English. PostgreSQL showed 60 rows on each node. The timer displayed 11:00:36 UTC and 11:15:36 UTC as consecutive scheduled times.
- S3 contained `raw/feeds/20261221T110040Z.json` at 26,762 bytes. AWS returned true for all four bucket public access blocks. Session cleanup also removes this bucket.

- At 11:16:05 UTC the next scheduled import created `raw/feeds/20261221T111605Z.json` at 26,686 bytes. The systemd service reported success and the next scheduled run was 11:31:05 UTC. Both database nodes now held 61 rows with `streaming|sync`. The 15-minute systemd interval permits small scheduling delays.

## Database outage

The application used its own SQLAlchemy connection factory from the web subnet with the database reader account. The drill stopped PostgreSQL on the writer, without stopping EC2 or promoting a replica. The following is a condensed excerpt from the live checks.

```text
streaming|sync
10.20.20.10 False mokhber-replicated 60
10.20.21.10 True mokhber-replicated 60
READ FAILOVER VERIFIED
streaming|sync
10.20.20.10 False mokhber-replicated 60
SYNCHRONOUS REPLICATION RESTORED
```

The Boolean is PostgreSQL's recovery state. True indicates the standby. The proof row and news count survived the service outage. This exercise tested automatic read fallback and resynchronization. The [separate zonal trial](ZONE-DRILL.md) tested writer promotion with both zone A instances stopped and all three trial subnets isolated. A physical zone-wide power interruption remains outside the scope of these tests.

## Automatic scaling

The web group's minimum, starting desired and maximum capacities were 2, 2 and 4. Both policies were enabled and each had two CloudWatch alarms. A capped series of home page requests ran from CloudShell. The ALB's one-minute RequestCountPerTarget sums reached 30, 30 and 29.5 at 11:08, 11:09 and 11:10 UTC, above the target of 25. CPU tracking was configured for 55%.

CloudShell completed 325 requests. At 11:13:07 UTC the high alarm triggered the Traffic policy. Desired capacity rose automatically from 2 to 3. At 11:13:15 UTC EC2 Auto Scaling started the additional instance. No manual capacity change was used.

The third server joined us-east-1b at 10.20.11.203 without a public address. The load balancer reported **three healthy targets**. All three application hosts passed the news query check and the public WebSocket retest rendered 50 cards. At 11:30:37 UTC the low traffic alarm lowered the desired capacity from three to two. Both remaining web targets were healthy in separate zones.

## Original release checks

The original, pre-upgrade release was `mokhber-lab.tar.gz` with SHA-256 `781af716e9c44d833ca610f043a5cb762aa9d5a8ac3bfc3c79e21feb3787d22e`. Rebuilding changes archive timestamps. The local suite passed 13 tests including sparse-column SQL, file consistency, diagram structure, private networking, storage and scaling policy checks. CloudFormation lint passed for us-east-1.



## HTTPS and six-publisher upgrade

Both CloudFront stacks reached CREATE_COMPLETE. The browser connected to Streamlit over HTTPS and showed the data library link and 50 of 107 articles within the selected date range. The public ALB origin remains HTTP. No custom domain was used.

The 11:37 UTC import processed 140 items across six publishers. The three Egyptian outlets used Google News RSS with publisher attribution checked against source domains. This verifies headline coverage only. The original Selenium and paid-key scrapers were not run. After URL deduplication and inclusion of earlier imports, both PostgreSQL nodes held 143 records.

| Live check | Result |
|---|---|
| Missing membership on CSV, invalid membership on JSON | 403 for each |
| Anonymous registration, then repeat sign-in | 201 then 200 |
| Signed-in JSON and CSV | 200 and 143 records each, all six publishers |
| Browser sign-out | Both download buttons disabled |
| Writer service stopped, EC2 still running | Application read 143 records on standby |
| Writer service restarted with S3 ownership guard | 143 records on primary, streaming and synchronous |
| Standby monitor | Running and declined promotion while the writer instance was running |

At this stage, unit tests simulated an EC2 stop and promotion. The later trial above exercised that path on live EC2 instances. No live Gemini request was made. The 20 tests at the time of the upgrade covered registration, source checks, simulated scoring and promotion races. The deployment archive also contains the local score import helper. Its SHA-256 is `d1ff182055d962061c8cac529bff07e6db2f122d5e9e9b1c53dd86318643a63a`.
