# caddy-secure

Caddy with the Cloudflare DNS plugin, built from source with `xcaddy` on Chainguard images. All building, scanning, signing and verification run in GitHub Actions. Nothing needs installing locally. Images are published to GHCR and referenced by digest.

## Workflows

| Workflow | Runs on | What it does | Publishes? |
|---|---|---|---|
| [build-caddy](.github/workflows/build-caddy.yml) | every PR and push to `main` | Builds the Chainguard image, scans it with grype, and smoke-tests it. On `main` only, it also pushes, signs and attests the image, then verifies it. | `main` only |
| [compare-bases](.github/workflows/compare-bases.yml) | PRs/pushes that change a Dockerfile, the Caddyfile or the comparison script; also manual | Builds the same Caddy on Alpine and on Chainguard, then compares their CVEs | No (report only) |

The tools are installed on the runner. grype comes from `anchore/scan-action`, syft from `anchore/sbom-action`, cosign from `sigstore/cosign-installer`, and `gh` is preinstalled.

## build-caddy pipeline

```text
PR / push ──► build (xcaddy on cgr.dev/chainguard/go, runtime chainguard/static)
             ──► grype gate: fail on High/Critical CVEs that have a fix
             ──► smoke test: Cloudflare plugin loaded, serves HTTP, uid 65532, no shell
   main only ──► push amd64+arm64 to GHCR, tagged by commit SHA
             ──► cosign keyless sign (GitHub OIDC → Fulcio, logged in Rekor)
             ──► SBOM (syft, SPDX) attested with cosign
             ──► SLSA build provenance (actions/attest-build-provenance)
             ──► verify signature, SBOM attestation and provenance
```

Images are scanned on the runner before anything is pushed. A vulnerable image never reaches GHCR. PRs run every step up to the smoke test, and never push or sign.

The run's **summary page** shows the published digest and the commands to verify it.

| Stage | Generic enterprise pattern | This repo |
|---|---|---|
| CI/CD | Jenkins on Fargate | GitHub Actions |
| Build | Kaniko | Buildx, multi-stage, xcaddy on Chainguard Go |
| Registry | immutable tags | GHCR, referenced by digest |
| Base image | unspecified | Chainguard `static`: no shell, no package manager, uid 65532 |
| Scan | (none) | grype gate before push |
| Sign | (none) | cosign keyless |
| SBOM | (none) | syft SPDX, cosign attestation |
| Provenance | (none) | SLSA via GitHub attestations |

## Pinning and patching

- **Base images** are pinned by digest in both Dockerfiles.
- **Caddy, xcaddy and the Cloudflare plugin** are pinned with `ARG`s: Caddy `v2.11.9`, xcaddy `v0.4.7`, plugin `v0.2.4`.
- **Two Caddy dependencies are patched at build time.** Caddy 2.11.9 pins versions with fixed High CVEs, and xcaddy `--replace` swaps in the fixed ones:
  - `github.com/klauspost/compress` → `v1.20.2` (GO-2026-6865)
  - `golang.org/x/net` → `v0.62.0` (GO-2026-6860)

  Remove these once an upstream Caddy release includes the fixes.
- **Every Action** is pinned to a commit SHA.
- **[Dependabot](.github/dependabot.yml)** opens PRs to bump the base image digests (daily) and the Actions (weekly). Each PR goes through the scan gate.

## Alpine vs Chainguard: CVE comparison

[Dockerfile.alpine](Dockerfile.alpine) builds the same Caddy as the main [Dockerfile](Dockerfile). It uses the same versions, dependency patches, Caddyfile, non-root user and ports. Only the base image differs:

| | Build stage | Runtime |
|---|---|---|
| Chainguard | `cgr.dev/chainguard/go` | `cgr.dev/chainguard/static` |
| Alpine | `golang:1.27.4-alpine3.24` | `alpine:3.25.0` + `ca-certificates`, `mailcap` |

To run it, open **Actions → compare-bases → Run workflow**, or push a change to either Dockerfile. The table appears on the run's summary page. It also includes Docker Hub's official `caddy:latest`, which is Alpine-based, as a real-world reference. Raw grype and syft JSON is attached to the run as the `cve-comparison` artifact. The workflow runs [scripts/compare-images.py](scripts/compare-images.py).

How to read the numbers:

- **CVEs are counted by unique ID.** Alpine builds `busybox`, `busybox-binsh` and `ssl_client` from one source, so grype reports each busybox CVE three times.
- **OS-package CVEs** come from the base image. This is the number Chainguard changes.
- **Go-module CVEs** are in the Caddy program and are the same on any base. Bumping Caddy or its dependencies fixes them; changing the base doesn't.
- **Attack surface** is reported too: package count, and whether a shell and package manager are present.

## Run the image

```sh
# default config (plain HTTP on :8080)
docker run --rm -p 8080:8080 ghcr.io/cdrobey/caddy-secure/caddy-cloudflare@sha256:<digest>

# real TLS via Cloudflare DNS-01 (token: Zone.Zone:Read + Zone.DNS:Edit)
docker run --rm -p 443:8443 \
  -e CF_API_TOKEN=... -e ACME_EMAIL=you@example.com -e SITE_DOMAIN=demo.yourdomain.com \
  -v "$PWD/examples/Caddyfile.cloudflare:/etc/caddy/Caddyfile:ro" \
  -v caddy-data:/data \
  ghcr.io/cdrobey/caddy-secure/caddy-cloudflare@sha256:<digest>
```

Take the digest from the build-caddy run summary. The container runs as non-root and listens on 8080/8443. Map host ports 80 and 443 onto those.

GHCR packages start private, even though this repo is public. Either `docker login ghcr.io` first, or make the package public under its *Package settings*.

## Verifying as a consumer

build-caddy already verifies every published image in its last step. To check one yourself outside CI, [scripts/verify.sh](scripts/verify.sh) runs the same checks. It needs `cosign` and `gh`:

```sh
scripts/verify.sh ghcr.io/cdrobey/caddy-secure/caddy-cloudflare@sha256:<digest>
```

## Bumping versions

1. Edit the `ARG`s (`CADDY_VERSION`, `CLOUDFLARE_DNS_VERSION`, `XCADDY_VERSION`, `COMPRESS_VERSION`, `XNET_VERSION`) in **both** `Dockerfile` and `Dockerfile.alpine`. Keep them identical so the comparison stays fair.
2. Open a PR. build-caddy runs the scan gate and smoke test. compare-bases posts the updated comparison. Nothing is published until the PR merges to `main`.
