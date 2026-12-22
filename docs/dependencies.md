# Dependency maintenance

Maintenance history begins with the 2026-10-03 modernization candidate.
Source changes and image qualification do not establish a production rollout;
the exact deployed revision/digest is recorded separately in release receipts.

## .NET packages

October 15 image qualification found fixable HIGH/CRITICAL findings in the old
10.0.12 shared runtime. That update pinned ASP.NET **10.0.13** by verified
MCR manifest digest, following Microsoft's [October security release](https://github.com/dotnet/core/blob/main/release-notes/10.0/10.0.13/10.0.13.md).
Build SDK and package locks remain at the versions described below. CI checks
the new exact image with the same smoke test and unsuppressed vulnerability gate.

November 5 image qualification subsequently identified
[CVE-2026-111497](https://github.com/advisories/GHSA-p3jp-9v83-76w9) in
10.0.13 and [CVE-2026-109518](https://ubuntu.com/security/CVE-2026-109518)
in Noble's APT 2.8.3. That release pinned ASP.NET **10.0.14-noble** to its
verified MCR manifest digest. The image explicitly refreshes `apt` and
`libapt-pkg6.0t64` from the Noble repositories alongside `ffmpeg`; APT retries
are disabled during these commands to avoid the vulnerable retry path before
the package update completes. Noble's APT fix is 2.8.4ubuntu0.1 or later.
SDK/package locks are unchanged. The resulting image must pass the same
qualification and vulnerability gate, with no advisory suppression.

November 14 revalidation of the delayed player-control release found new fixable
HIGH ASP.NET Core findings CVE-2026-114146, CVE-2026-114147 and CVE-2026-114149.
The runtime now pins **10.0.15-noble**, verified against MCR's manifest bytes and
digest header, following the [November security release](https://github.com/dotnet/core/blob/main/release-notes/10.0/10.0.15/10.0.15.md).
The SDK, package locks and player changes are unchanged. Qualify and scan the
new exact image before deployment; the previous scan remains dated evidence.

The December maintenance update pins ASP.NET **10.0.16-noble** and SDK
**10.0.402**. The Service project pins `Microsoft.Bcl.Cryptography` 10.0.16
because IdentityModel still permits 10.0.2. The same Microsoft
[security advisory](https://github.com/dotnet/runtime/security/advisories/GHSA-jhxf-6qff-p2jg)
covers the runtime and the standalone package.

All five projects target .NET 10. `global.json` pins the SDK without
roll-forward. JWT bearer authentication is at 10.0.16. EF Core packages and
the local `dotnet-ef` tool are aligned to 10.0.12; the PostgreSQL provider is 10.0.3. The unused web
code-generation package is removed. The updated xUnit 2/test tooling no longer
pulls the legacy .NET Standard HTTP/regex packages. Test package wildcards are
replaced with explicit versions.

Keep the native SQLite version independent of EF's minimum bundle. An explicit
`SQLitePCLRaw.bundle_e_sqlite3` 3.0.5 reference and `SourceGear.sqlite3` 3.53.4
replace that library, following the maintainer's
[v3 upgrade notes](https://github.com/ericsink/SQLitePCL.raw/blob/main/v3.md).
The integration test queries `sqlite_version()` through the actual EF
connection and rejects versions below the 3.50.2 security fix. Keep both the
SQLite and PostgreSQL migration histories.

Hangfire.Core permits Newtonsoft.Json 11.0.1. The Web project explicitly pins
13.0.4 to prevent the patched serializer from depending on another development
tool's incidental version override. Revisit that reference when Hangfire's
minimum dependency becomes safe.

`Directory.Build.props` enables direct **and transitive** NuGet auditing, from
low severity upward. NU1900–NU1905 are errors, including failure to retrieve
audit data. No advisory is suppressed. `NuGet.Config` uses the official v3
NuGet source. Each project has a committed `packages.lock.json` containing the
resolved versions and package hashes. CI and Docker restore in locked mode;
Docker publishes with `--no-restore`.

```bash
dotnet restore "ST2 NetFilmx.sln" --locked-mode --force --no-cache
dotnet list "ST2 NetFilmx.sln" package --vulnerable --include-transitive
dotnet tool restore
```

To deliberately update a dependency, edit its project version, regenerate
the graph with `dotnet restore "ST2 NetFilmx.sln" --force-evaluate`, review all
lockfile changes and repeat the audit/tests. Do not work around audit failures
by disabling `NuGetAudit` or suppressing advisories.

## Browser libraries

`NetFilmx_Web/package.json` and `package-lock.json` track the checked-in browser
libraries: Bootstrap 5.3.8, jQuery 3.7.1, jQuery Validation 1.22.1 and Microsoft
unobtrusive validation 4.0.0. npm and Node are development/CI tools; the deployed
ASP.NET app serves the committed files and needs no Node process.
The [subtitle player](subtitles.md) additionally pins local Vidstack, captions,
icons and HLS libraries, with licence files and deterministic vendor checks.

The previous jQuery Validation 1.19.5 is affected by
[CVE-2025-3573](https://github.com/advisories/GHSA-rrj2-ph5q-jxw2).
The shared validation partial explicitly sets `escapeHtml: true` before
unobtrusive parsing. DOM tests load the served files and shared partial, check
that malicious error HTML stays text, and verify valid/invalid email behavior.
The admin user form uses the existing local jQuery instead of loading a second
older CDN instance.

```bash
cd NetFilmx_Web
npm ci --ignore-scripts
npm audit --audit-level=low
npm run vendor:check
npm test
```

When updating these packages, regenerate their committed files with
`npm run vendor`, preserving upstream licenses. `vendor:check` compares both
the file inventory and bytes against installed locked packages. Vendor files
are excluded from Git line-ending conversion; `node_modules` is excluded from
Git and the Docker context. Do not edit generated third-party files by hand.

## Verification and limits

The October 3 .NET 10 locked restore/audit passed across all five projects.
The Release suite passed **256 .NET tests, none skipped**, including actual
SQLite/disposable PostgreSQL, native media tools, key-ring recovery and release
ownership. Existing nullable/compiler warnings remain. The final image is
qualified independently by the [delivery workflow](release-delivery.md).

Historical evidence: the October 2 candidate audit reported **zero NuGet findings across five
projects**, including transitives, and **zero npm findings**, including test
dependencies. The loaded Linux native SQLite reports 3.53.4. Local verification
passed 187 .NET tests (none skipped) using real SQLite/disposable PostgreSQL and
three DOM tests. Isolated negative controls rejected a dependency/lockfile
mismatch with NU1004 and a vulnerable package with NU1903; disabling HTML
escaping made the XSS regression fail.

The CI build tests the browser packages as well as .NET. A separate read-only
dependency workflow repeats both audits every Monday and on dependency PRs.
Its scheduled runs begin after that workflow reaches the default branch; they
are not production deployment jobs.

A clean package audit establishes absence of currently reported package
advisories, not absence of application vulnerabilities. It does not qualify
VPS packages, the full container OS or external CDN resources (including the
currently unversioned Vidstack loader). Media-player/CDN pinning and playback
acceptance remain open. Local HTTP controls/shared Data Protection and the
candidate delivery path have regression coverage; live proxy, mount, recovery
and rolling acceptance remain separate. The unused root-level MVC template
is not the built Web project. The .NET 10 base digests, native-tool image smoke
and vulnerability gate are recorded in the delivery guide/workflow.
