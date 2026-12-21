# Mokhber on AWS | Evidence for the live demonstration

See [slides 16–18](../presentation/Mokhber-AWS.pdf#page=16) and the [later zonal drill](ZONE-DRILL.md) for the live automatic promotion, committed write and [full CloudShell transcript](trial-proof.txt). The two service tests below used the original stack. The zonal test used a disposable copy with its own database. The [three design scenarios](DESIGN.md#three-failure-scenarios) explain what would happen under different conditions.

**AWS Academy Cloud Foundations · us-east-1 · 21 December 2026 · Times in UTC**

Start with the [single-page diagram](../architecture/Cloud-Foundations.pdf) or [edit the drawing](../architecture/Cloud-Foundations.drawio). The [deployment record](EVIDENCE.md) covers the original release and the later upgrade. The excerpts below are transcribed selections from CloudShell. The original log files are not bundled. The web and database exercises ran separately. Both stopped a service while leaving its EC2 instance running.

## What the audience can verify

| Question | Observation | Slide |
|---|---|---|
| Did both zones serve the system? | One healthy web target and one database node in each of us-east-1a and us-east-1b at baseline. | 2–4, 11 |
| Did the fleet respond automatically? | The traffic alarm raised desired capacity from two to three at 11:13:07. The third target became healthy. The low alarm lowered desired capacity to two at 11:30:37. | 7 |
| Can a new reader still open the dashboard? | A secure WebSocket session rendered 50 cards with only the second target healthy. | 8 |
| Did a query actually reach the other database? | The server address changed to 10.20.21.10. PostgreSQL reported recovery mode, the expected test row and 143 news rows. | 9–10 |
| Were files external and servers private? | Five raw feed objects were present in S3. The check verified all four S3 public access blocks and found no public instance addresses. | 5, 11 |
| Were exports protected? | Missing and invalid codes received 403. A registered user received 143 records each in CSV and JSON. | 6 |

## Live test A · A web service stopped

Selected lines from `web-proof.log`, produced by [web_drill.py](web_drill.py). Two lines related to the temporary restart timer are omitted. The script launched a new client against the CloudFront viewer from the surviving instance, using the [Streamlit probe](smoke.py).

```text
11:49:11 BASELINE ['us-east-1a', 'us-east-1b']
Finished 0 **Showing 50 of 107 articles** cards 50
11:49:18 STOPPED us-east-1a Streamlit only
11:49:46 ISOLATED us-east-1a unhealthy us-east-1b healthy
Finished 0 **Showing 50 of 107 articles** cards 50
11:49:49 FRESH HTTPS SESSION PASSED us-east-1b
active
11:50:11 RESTORED ['us-east-1a', 'us-east-1b']
Finished 0 **Showing 50 of 107 articles** cards 50
```

The load balancer reported the unhealthy target 28 seconds after the recorded stop. The new session completed 31 seconds after the stop. The script restarted the service and observed two healthy targets at 53 seconds. These observations include polling delays and the scripted restart. Existing WebSockets could have dropped. The test did not measure downtime or application availability during every second of the drill.

## Live test B · The PostgreSQL writer service stopped

Selected lines from `upgrade-verify.log`, produced by [check.py](check.py) with the `drill` argument after the six-publisher upgrade.

```text
Healthy 2
Zones ['us-east-1a', 'us-east-1b']
Zones ['us-east-1a', 'us-east-1b']
Private addresses only
Private snapshots 5 raw/feeds/20261221T113707Z.json 96044 bytes
ASGAverageCPUUtilization 55.0 enabled True alarms 2
ALBRequestCountPerTarget 25.0 enabled True alarms 2
streaming|sync
10.20.20.10 False mokhber-replicated 143
10.20.20.10 False mokhber-replicated 143
streaming|sync
10.20.21.10 True mokhber-replicated 143
READ FAILOVER VERIFIED
streaming|sync
10.20.20.10 False mokhber-replicated 143
streaming|sync
SYNCHRONOUS REPLICATION RESTORED
```

The first two identical database results came from different web hosts. The application then opened a fresh connection while the writer service was down. This query identifies which server answered.

```sql
SELECT inet_server_addr(), pg_is_in_recovery(), id,
       (SELECT count(*) FROM news)
FROM proof;
```

True indicates that the responding node was a standby. The marker and row count matched across all stages. This checks read continuity and subsequent resynchronization. It cannot establish that every field in every row matched, that writes continued or that a full Availability Zone outage would be transparent. The [recovery monitor](recover.py) declined to promote while EC2 was still running. The [local tests](../tests/test_features.py) simulated a confirmed stop, an ambiguous outage and a restart race. All 20 repository tests passed using the project dependencies.

## Repeat the demonstration

1. In a fresh course session, follow [the sandbox runbook](README.md) to deploy the included `mokhber-lab.tar.gz`, enable both HTTPS sites and run the upgrade. Use only this isolated classroom environment. Upload the additional `web_drill.py` to CloudShell and place it beside `run.py` and `smoke.py` in the extracted `mokhber` directory. The drill is a separate file so the original release stays unchanged.
2. Run `python3 check.py` and `python3 library_check.py`. Wait for exactly two healthy targets in different zones, synchronous replication and an idle import service.
3. Run `python3 -u web_drill.py`. Confirm the healthy pair returns and the final page renders before continuing. If a check fails, inspect the target states and the affected service with Systems Manager. Stop the demonstration until the pair is healthy.
4. Between imports, run `python3 -u check.py drill`. Confirm that the standby answers and the writer returns with synchronous replication. Both scripts arrange a safety restart and explicitly restart the affected service during cleanup.
5. Run the capped 325-request exercise in the runbook separately. Inspect the scaling activity history and note the alarm causes. Leave desired capacity under the policies' control. Save evidence before ending the session. Article counts, timings, instance addresses and traffic metrics can change.

The [repository snapshot](https://github.com/HassanG04/NHA-015-Cloud/tree/20d97dd66e6ac64c8ebc6645fde8e027efb66e89) supplies the original release. This packet adds the later web drill and this evidence guide. The deployment archive SHA-256 is `d1ff182055d962061c8cac529bff07e6db2f122d5e9e9b1c53dd86318643a63a`.
