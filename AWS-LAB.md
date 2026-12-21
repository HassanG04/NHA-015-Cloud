# Mokhber on an unrestricted AWS account

For Cloud Foundations, use the [sandbox procedure](sandbox/README.md). The Terraform and Fargate instructions below require a different account.

[Editable draw.io architecture](architecture/Mokhber.drawio) · [PNG](architecture/Mokhber.png) · [PDF](architecture/Mokhber.pdf)

The lab is disposable. Run it only while someone can monitor billing and clean up. Each active session includes a public HTTPS dashboard, two private Fargate tasks, a private Multi-AZ PostgreSQL instance and a scheduled pipeline. Ending the session takes the dashboard offline. The independent AWS deployment does not contact the original database or write into its bucket.

## Account compatibility check

The AWS Academy Cloud Foundations sandbox used for this project does not support the Fargate deployment. Use the [EC2 sandbox deployment](sandbox/README.md) there. Check your course restrictions and available credits before starting a session.

| Sandbox README | Effect on this stack |
|---|---|
| Only us-east-1 | Matches the example configuration. |
| PostgreSQL allowed, Multi-AZ RDS forbidden, gp2 only up to 100 GB | The template requests Multi-AZ and 50 GB gp3. Changing storage alone cannot satisfy the failover design. |
| IAM read-only except service-linked roles, pre-created LabRole available | Default task and orchestration role creation cannot work. |
| ECS, Fargate, ECR, Cognito, Secrets Manager, Step Functions and EventBridge Scheduler absent from the supported list | No documented support for the approved compute, sign-in or scheduling paths. |
| Session cleanup deletes all AWS data and resources | S3 data, remote Terraform state and ECR images cannot be assumed to persist. |

Use a separate environment that supports these requirements. The [Cloud Foundations results](sandbox/EVIDENCE.md) cover a pair of self-managed PostgreSQL servers and EC2 Auto Scaling.

## Before spending credits

1. Confirm the current lab balance and expiry, region, Fargate quotas and permitted services. The example below assumes a $100 annual budget. No program here can enforce the credit ceiling or renew expired credentials. Check the balance before and after every session. Plan for the account's billing delay.
2. Reserve $60 for active use, $20 for retained resources and $20 contingency. A previous production model averaged about $0.48/hour. Four hours at that rate would be about $1.92, excluding startup, minimum charges, uploads, image storage, snapshots and external Gemini costs. This is an illustration. Three collectors use Chromium, so their measured compute may differ from the initial estimate. Check the [AWS calculator](https://calculator.aws/) first.
3. Use **only a dedicated lab account**. The template needs two available AZs, a free VPC allocation, two EIPs and NAT gateways, ALB, ECS, PostgreSQL 16 Multi-AZ with pgvector, IAM pass-role and service-linked roles, Cognito, SNS, S3, ECR, Secrets Manager, CloudWatch, Scheduler and Step Functions. If a service or role is blocked, record the restriction and stop before running the stack. The implementation does not silently drop a zone or substitute a single database.
4. Supply an existing public Route 53 zone, **unused** subdomain and matching issued ACM certificate in the chosen region. Cognito uses the HTTPS callback on that hostname. This project does not purchase a domain or replace existing DNS records.
5. Supply one dedicated Secrets Manager JSON secret containing five strings named `NYT_API_KEY`, `GUARDIAN_API_KEY`, `GEMINI_API_KEY`, `READER_PASSWORD` and `WRITER_PASSWORD`. Generate distinct random passwords. RDS creates its own managed master secret. Application credentials are injected at task start. Rotate application values and rerun migration with the service drained. Never put secrets in Git, the Docker build context or Terraform inputs.
6. Verify that each publisher permits the intended collection, storage, processing and redistribution. The exact source labels are `bbc`, `theguardian`, `nytimes`, `Ahram`, `GomhuriaOnline` and `youm7`. The default export allowlist is empty. Add only sources approved for all seven processed fields. Public pages are readable without login. CSV and JSON require a verified Cognito account. Raw text and embeddings are excluded from these files. Anonymous users can still read public articles.
7. Keep Google billing separate. Review Gemini availability, data handling and quotas. The Arabic model defaults to Gemini 3.5 Flash-Lite and can be set with GEMINI_MODEL. Validate Arabic results before use. The English image embeds Qwen. Verify artifact rights and test model resource use before enabling the schedule.

## Local checks

Use Python 3.11+, Terraform 1.11.4 and a Docker engine for Linux amd64. Run commands from the repository root in a clean virtual environment.

```powershell
python -m pip install boto3 "PyJWT[crypto]>=2.10,<3" psycopg2-binary
python -m unittest discover -s tests -v
terraform -chdir=infra init -backend=false
terraform -chdir=infra validate
terraform -chdir=infra test
docker build -t mokhber-web:local Streamlit
python tests/pg_smoke.py
```

The Docker test runs PostgreSQL with pgvector and TLS on an isolated network, runs the migration twice and renders Streamlit against synthetic records. All test data is disposable. To build a processor manually, use the shared processor context, for example `docker build -f processor/english_processor/Dockerfile processor`. The loader and scrapers use their own folders.

## Provision a timed session

Use temporary AWS credentials through the SDK credential chain. Keep the session valid for the entire run including teardown. Configure `ops/lab.json` from the example. This must contain resource identifiers only. Use a globally unique new lowercase bucket name. The companion state bucket appends `-state`. Keep `name` equal to `mokhber-lab`.

```powershell
Copy-Item ops/lab.example.json ops/lab.json
# Fill in the account, region, dependencies, approved sources and alert owner first.
$account = (Get-Content -Raw ops/lab.json | ConvertFrom-Json).account
python ops/lab.py check
python ops/lab.py bootstrap --confirm-account $account
python ops/lab.py publish --confirm-account $account
python ops/lab.py session --minutes 90 --confirm-account $account
```

**What each action does**

- `check` verifies identity and visibility of the pre-existing resources. It cannot prove Create or PassRole permissions. The default IAM layout creates scoped roles. The optional roles map accepts pre-existing role ARNs for execution, flow, scheduler, migrate, web, loader, arabic, english, bbc, guardian, nyt, ahram, gomhuria and youm7. A supplied role needs the appropriate service trust and equivalent policy in infra/permissions.tf.
- `bootstrap` creates private, versioned, encrypted data and state buckets and ten persistent ECR repositories. It refuses to reconfigure an existing untagged bucket. These resources incur charges even when the stack is offline.
- `publish` builds and pushes all ten images. It writes the digest manifest to the private state bucket only after every push succeeds. Allow extra time for model downloads. Check ECR scans. Keep the previous known-good version of images.json and its digests for rollback.
- `session` initializes a separate S3 backend with locking, automatically applies the lab plan, migrates PostgreSQL, replays retained processed manifests, starts both web targets and checks health and the anonymous export redirect. It then enables the 15-minute schedule. Confirm the SNS subscription. Its timer starts before setup. At the deadline it attempts teardown in a finally block. **This is a local timer**. Keep the process awake. Long AWS operations can exceed the requested time. It cannot clean up after a hard crash, expired token or interrupted network. Allow at least an hour of extra session time for cleanup, longer for slow jobs.
- `smoke` repeats the live HTTP checks. `up` leaves the stack running with no timer. Use it only for supervised recovery. Avoid concurrent runs and never point these commands at a production account.

## Cleanup and recovery

If interrupted, obtain fresh credentials for the same lab, verify the account and state bucket, then run this recovery command from the same configuration.

```powershell
python ops/lab.py down --confirm-account $account
```

This disables new scheduled starts, waits for active workflows and destroys the managed lab stack. **The lab database, web service, Cognito users and log group are disposable.** Save required evidence before cleanup. Future sessions replay processed S3 objects using the database ledger. Users must register again. Back up any other test data explicitly. The app does not persist manual SQL edits across sessions.

Confirm that Terraform state is empty and that RDS, compute tasks, load balancers, NAT gateways, EIPs and unfinished jobs are gone. Check retained snapshots, S3 object versions, ECR layers, DNS and Secrets Manager charges separately. Preserve the state bucket until teardown has been confirmed. Use retention limits consistent with publisher terms. The annual allowance is a ceiling, not a goal.

## Evidence to collect in the lab

| Requirement | Verification |
|---|---|
| Two zones | Capture the ALB subnet mapping, two healthy web tasks in different zones and RDS standby placement. |
| Autoscaling | Use controlled dashboard traffic. Record the 60% CPU target, rise above two tasks, stable reads and eventual scale-in. |
| Failover | Record a committed article ID. Initiate a supervised RDS reboot with failover in the disposable lab. Measure reconnect time and confirm the same article via the original endpoint. Test restoring a backup separately and remove the test instance. |
| External files | Compare S3 keys across replacement tasks and restore the next session from processed manifests. |
| Private servers | Inspect task ENIs, security groups, per-zone NAT routes and DB subnet isolation. Confirm no public task or DB IP. |
| Downloads | Try signed-out, expired, unverified and verified accounts. Check Unicode, CSV escaping, source restrictions, and copied URLs. |
| Scheduling | Record a full cycle, a failed source and a delayed cycle. Overlap is reported as a failed execution rather than starting a second full cycle. Pending raw items and manifests are scanned on the next successful run. |
| Recovery | Test the ECS deployment circuit breaker with a failed revision in the lab. Restore a known-good image manifest before the next run. |

## Release and diagram maintenance

GitHub Actions validates pull requests and main pushes. Manual lab jobs require a protected learner-lab environment, review rules, OIDC trust limited to this repository and environment, a role supporting a three-hour session, secrets LAB_DEPLOY_ROLE and LAB_CONFIG, and variables LAB_ACCOUNT and LAB_REGION. If Academy disallows OIDC, use local temporary credentials with the same CLI. No pipeline runs against AWS on push.

The single-page draw.io source embeds [official AWS icons](https://aws.amazon.com/architecture/icons/) from the July 2026 package. Open it in diagrams.net. Nodes, connectors and labels are editable. To regenerate all three files on Windows with Arial and Pillow, run `python architecture/draw.py PATH_TO_AWS_ICON_ZIP` in the project folder. Regenerating replaces manual edits. The PNG and PDF are rendered by the same layout generator.

