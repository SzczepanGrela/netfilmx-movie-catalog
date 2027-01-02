# Immutable web image delivery

## Protected release procedure (2026-12-31)

1. Use the **CI/CD** run on `main`. Save the exact digest and revision from
   the publish summary or `release-<commit>/release.txt` artifact. Record the
   currently serving pair as the recovery target. Keep both images in GHCR.
2. Select **Deploy → Run workflow → main → verify** (default) with the
   **currently serving** pair. Preflight checks both provenance and SPDX
   attestations against the image revision, workflow and main ref. After
   production review, the runner checks private health and the public
   application without requesting the deployment token. This tests the route,
   not the token or the right to deploy.
3. Before accepting the contract, check the live web container, shared keys,
   schema, backups, effective resource limits and readiness. For API versions
   that redact commands, record the host checks for the exact command and
   options. Only then include
   `"operator_verified":["custom_docker_run_options","health_check_command"]`
   alongside both expected values in the private contract. This covers only
   omitted fields. Null or changed values still fail. Recheck on configuration
   changes. Restrict the expiring CI credential to this web resource.
4. With the contract accepted, select **deploy** with the active pair first.
   Expect a no-op and smoke checks. Then explicitly approve the candidate,
   observe overlap/readiness and run the same workflow with the saved pair to
   rehearse rollback. Promote the qualified candidate again after inspection.
   Check the job results. A skipped deployment does not count as acceptance.
5. A changed Worker source, media catalogue, database catalogue or migrations
   requires a coordinated release. Missing Git objects also stop the job before
   any write. The comparison cannot prove all application-level compatibility.
   Recheck these constraints for recovery too. Keep automatic promotion off
   until the acceptance criteria below pass. Each promotion requires review.

## Withdrawing a web replica before shutdown

Only enable `Deployment__DrainOnStop=true` on rolling web replicas. Leave it
unset for local development and single-instance processes. The upload worker
skips the wait. The runtime setting requires the following **container**
configuration, which overrides the image defaults.

* Run `dotnet NetFilmx_Web.dll healthcheck` every 2 seconds, with a 5-second
  timeout, 3 consecutive failures and a 30-second start period.
* Send SIGTERM with at least 30 seconds before a forced stop. Confirm the
  effective values on the running container. Update the reviewed deployment
  contract when changing these settings.
* Confirm that the Docker provider removes unhealthy replicas and that a
  second, healthy replica serves the same route before stopping the old one.

On SIGTERM the container probe requests `/health/ready?routing=1` and gets
503. Kestrel continues serving for 16 seconds before its normal shutdown.
This budgets time for a pending check, three probe intervals and proxy
propagation. Public `/health/ready` still checks the database and revision
while the proxy converges. A failed dependency continues to return 503.

Run `infra/image-smoke.sh` to verify withdrawal, catalogue access during
shutdown, clean exit and restart. During rollout also probe through the
proxy and compare its responses with Docker health and exit events. The
first switch retires a replica without this behavior. Repeat the switch
with a drain-enabled outgoing replica before assessing the result. A forced
kill or delayed proxy update can still interrupt requests.

## Earlier milestones

NAB26-1, 2026-10-26: the first public launch at main `a5a0d90` is accepted.
The next candidate adds [anonymous protected playback and admin-only access](playback-protection.md).
Its separate coordinated cutover/closed rollback contract supersedes direct-public-media assumptions;
historical launch/media results below retain their date and scope. No new production change is implied.

Updated 2026-10-22 under the operator's clarified policy. Preparation, bootstrap
and migration may interrupt service. Final Coolify operation still requires
readiness-gated rolling releases and backups of necessary new data/keys/configuration.
No numerical uptime SLA or HA is introduced. [PR #1](https://github.com/SzczepanGrela/netfilmx-movie-catalog/pull/1)
stays draft; this documentation update performs no merge, publication or deployment.

Coordinator's October 18 readback found missing protections; October 20
readback confirms main/production protection and both flags explicitly false.
Refresh relevant readback before execution and supply remaining private
target/access values as listed in
[the first-release plan](first-release-plan.md#coordinator-inputs-before-execution).

## Three delivery stages

| Stage | Operator outcome |
| --- | --- |
| A — First catalogue launch | One web, fresh persistent PG, new accounts/empty history, persistent keys, explicit migration/import, effective caps and actual public HTTPS/login/player smoke. Cutover may have downtime; bootstrap is separate from the normal releaser |
| B — Operational closeout | Actual rolling/compatible rollback, shared keys/schema and bounded overlap, scheduled protected backups of new PG/keyring/required configuration with proportionate isolated restore and failure verification |
| C — Upload/worker activation | Separate staging/queue/source/encoder lifecycle, recovery and capacity acceptance; flags remain false through A/B |

First routing completes A only. The ordered commands, expected results and stop
actions are in [the existing release plan](first-release-plan.md#a--ordered-first-launch-instruction).
No further backup refresh/off-host/restore of old NetFilmx is required. Preserve
legacy copies, containers, media and accepted historical results.

The fresh database target is now [PostgreSQL 18.6 with pinned storage/configuration](postgresql18.md).
NP18-1 qualifies the database change locally without another film/browser round;
previous PG16/media evidence is historical. Coolify startup awaits coordinator review.

## Build and qualify once

- Five projects, SDK/tooling and ASP.NET/EF dependencies use .NET 10. The SDK is
  pinned in `global.json`; Docker SDK/runtime tags also have manifest digests.
- CI performs audited locked NuGet/npm restores, .NET tests against disposable
  PostgreSQL/SQLite, DOM/vendor checks and Python release regressions.
- The container job builds one image with the full source SHA in both OCI
  metadata and assembly metadata. `/health/ready` returns that revision.
- `infra/image-smoke.sh` uses isolated disposable resources, no host port and
  synthetic credentials. It verifies explicit migrations, UID/GID `10001`,
  private persistent keys, catalogue/assets, FFmpeg/ffprobe and restart.
- Trivy rejects fixable HIGH/CRITICAL findings and produces an SPDX SBOM.
  Unfixed findings remain visible; the gate is not a claim of no vulnerabilities.
- PR jobs have read-only tokens. Main publication loads the qualified image
  artifact, pushes it without rebuilding, records its GHCR manifest digest,
  and attaches GitHub provenance and SBOM attestations. The quality gate
  requires both application and container jobs to pass.

Local image IDs, source SHAs and published manifest digests are different.
No GHCR digest can be reported for local-only qualification.

## Promotion contract

The new workflows replace main-push SSH builds/deployments. Legacy launchers
fail closed; the ad-hoc SSH diagnosis workflow is removed. They neither learn
host keys nor prune shared Docker resources. Credential retirement still
requires a consumer inventory; deleting a script does not revoke credentials.

Automatic promotion requires repository variables `PRODUCTION_DEPLOY_ENABLED`
and `COOLIFY_RELEASE_CONTRACT_ACCEPTED` to equal `true`. Manual `deploy` also
requires the accepted-contract flag. Manual `verify` does not use either flag.
Only `main` may run preflight. Before enabling either entry point, configure
and read back main protection requiring `Quality gate` and a `production`
environment restricted to main with required operator review and no administrator
bypass. Follow the agreed single-operator review policy.
Workflow YAML alone does not prove those remote protections exist.

Production uses environment variable `PRODUCTION_URL` and environment secrets
`COOLIFY_URL`, `COOLIFY_APPLICATION_UUID`, `COOLIFY_TOKEN`, `TS_CLIENT_ID`,
`TS_AUDIENCE`, `COOLIFY_CONTRACT_JSON`. Source private API/resource identifiers
from secrets so runner environment logs mask them. Keep values out of public
docs, source, command logs and test artifacts. The contract is materialized
only under ignored `artifacts/`, mode `0600`, and removed after execution.

The JSON contract must describe the actual reviewed application: image repo,
Docker-image build pack, HTTP `8080` with no host binding, command readiness,
destination/domain/proxy settings, resource budgets, custom options and
rolling/network/retention settings. Its resource budgets must be measured for
NetFilmx. Synthetic test settings are not a production recommendation.
Review persistent PG/key-ring mounts, environment variables and effective
configuration separately. Staging/queue/provider-write access belongs to C;
it is not required for the uploads-disabled catalogue launch.
The client compares API application fields; it cannot prove mount contents,
worker flags, kernel restrictions or deployment-environment protections.

The private contract uses the GET response's `fqdn`, `redirect`, ports and
settings, with `settings.is_container_label_readonly_enabled` exactly `true`.
It supports Coolify-generated labels only. Do not include `domains` (a write-side
alias for `fqdn`) or `custom_labels` (hidden from ordinary read access). Old
contracts containing either field must be regenerated and reviewed before use;
missing fields are not silently accepted. The CI token needs `read`, `write`
and `deploy`, without `read:sensitive` or `root`. Reading custom labels using
`read:sensitive` would also expose unrelated application/server secrets.
The ordinary API contract checks the managed-label mode and routing inputs,
not the generated labels themselves. Inspect effective proxy labels during
operator acceptance and retain public routing/revision probes during release.
Neither runtime settings nor token scopes are changed by this client update.

`infra.coolify_release` validates attested digest/revision at workflow preflight,
then checks a healthy baseline, saved immutable rollback image, public
revision, private settings and absence of an active release. It patches only
the image tag, reads it back, queues one deployment and polls its UUID. During
overlap only the old/new revisions are allowed. Three consecutive probe
failures or a timeout cancel the release and require confirmed termination
before rollback. An uncertain write/status stops mutations for reconciliation.
Before any error-triggered rollback, the client confirms the candidate UUID
is terminal. A still-active candidate must complete bounded cancellation;
unknown/unreadable state or an unconfirmed queue reply stops mutations.
Unknown statuses are classified before public-probe failure handling. Bounded
HTTP protocol errors count as failed health probes; unexpected errors also pass
through the terminal-state guard. Rollback polling preserves uncertainty and
confirms termination on other post-queue failures. Known terminal failures
restore only the saved app digest and verify baseline behavior.

Stale automatic main releases are skipped. Manual dispatch can select an older
attested main digest and derive its revision. A healthy matching digest/revision
performs smoke verification without recreating the application.

## Bootstrap and stateful closeout

Image rollback does not reverse schemas, restore databases, reset accounts or
change media. Apply reviewed changes through the
[explicit migration operation](release-database.md), with workers disabled.
Review old/new schema compatibility; an incompatible migration may use a
maintenance window. Strict readiness rejects newer migration history, so an
arbitrary older image is not automatically a compatible rollback target.

This client requires an existing healthy digest-pinned release with the stable
health/catalogue contract. It cannot bootstrap a nonexistent Coolify resource
or migrate the legacy SQLite production directly. The first candidate resource,
private contract, database, keys, migrations/import and public cutover follow
**stage A** of [the first-release plan](first-release-plan.md). Use the same
published attested main digest for offline database preparation and initial web.
Keep both release flags false, record the acknowledged initial UUID and reconcile
uncertain outcomes before another write. Do not fabricate a healthy baseline,
skip its check or invoke the normal releaser to create the first deployment.

Until public bootstrap smoke passes there is no accepted new-image baseline.
On failure, retain new PG/keys and evidence, hold routing/maintenance and
inspect/fix/redeploy under the agreed instruction. A legacy SQLite image cannot
recover new PG state. Existing legacy copies/containers remain untouched;
no new legacy backup, off-host transfer or restore is a prerequisite.

**Stage B** then accepts actual rolling/rollback with a distinct compatible
successor, shared PG/keys, session behavior and measured overlap headroom.
Configure scheduled protected backups of the **new PostgreSQL, keyring and
required recovery configuration**: coordinator supplies destination/access,
local/off-host coverage, cadence, retention/capacity and recovery objectives.
Check a selected set in isolation and record useful failure visibility.
Reuse accepted app-specific local evidence; no universal replay of fault/load
drills or old-version restore. A persistent mount alone is not a backup.

After baseline/private-contract acceptance, separately approve manual promotion;
accept the real caller before enabling automatic promotion after B. Keep R1's
terminal-state and uncertainty rules above intact in both normal release paths.

**Stage C** retains separate shared staging/queue/retry/duplicate/encoder/source
recovery and full-film budgets. Uploads/worker stay false; catalogue rolling in B
does not imply safe active encoder handover. Process-local HTTP limits during
overlap still need a NetFilmx-specific review; another app's exception does not transfer.

HLS publication/readback, all 17 manifest references and local final-image
migration/import/restart/player qualification at `6f57dbb` are coordinator-accepted.
The former derivative/licence import blocker is resolved. Preserve the seven-film,
ten-VTT package and credits; do not repeat transfer, encoding or accepted media
tests. A still checks actual deployed app routing/login/player integration.
Sintel synchronization remains unresolved; deferred manual trials remain deferred.

See [work status](work-status.md) for evidence and the next operator step.
