# caddy-secure

Caddy with the Cloudflare DNS plugin, built from source with `xcaddy` on Chainguard images. GitHub Actions scans, signs, and attests each build, then publishes it to GHCR by digest.

## Pipeline

```text
PR / push ──► build (xcaddy on cgr.dev/chainguard/go)
             ──► grype gate: fail on fixable High/Critical
             ──► smoke test: plugin loaded, serves HTTP, non-root, no shell
   main only ──► push amd64+arm64 to GHCR, tagged by commit SHA, used by digest
             ──► cosign keyless sign (GitHub OIDC → Fulcio, logged in Rekor)
             ──► SBOM (syft, SPDX) attested with cosign
             ──► SLSA build provenance (actions/attest-build-provenance)
             ──► verify all of the above, as a consumer would
```

| Stage | Generic enterprise pattern | This repo |
|---|---|---|
| CI/CD | Jenkins on Fargate | GitHub Actions |
| Build | Kaniko | Buildx, multi-stage, xcaddy on Chainguard Go |
| Registry | immutable tags | GHCR, referenced by digest |
| Base image | unspecified | Chainguard `static`: no shell, no package manager, uid 65532 |
| Scan | (none) | grype gate *before* push |
| Sign | (none) | cosign keyless |
| SBOM | (none) | syft SPDX, cosign attestation |
| Provenance | (none) | SLSA via GitHub attestations |

### Pinning

- The Chainguard base images are pinned by digest. Caddy, xcaddy and the plugin are pinned with `ARG`s in the [Dockerfile](Dockerfile).
- Every Action is pinned to a commit SHA, so a re-tagged Action can't change the pipeline.
- [Dependabot](.github/dependabot.yml) opens PRs to bump the base image digests and the Actions. Each of those PRs goes through the scan gate.

## Run it

```sh
# smoke-test config (plain HTTP on :8080)
docker run --rm -p 8080:8080 ghcr.io/cdrobey/caddy-secure/caddy-cloudflare@sha256:<digest>

# real TLS via Cloudflare DNS-01 (token: Zone.Zone:Read + Zone.DNS:Edit)
docker run --rm -p 443:8443 \
  -e CF_API_TOKEN=... -e ACME_EMAIL=you@example.com -e SITE_DOMAIN=demo.yourdomain.com \
  -v "$PWD/examples/Caddyfile.cloudflare:/etc/caddy/Caddyfile:ro" \
  -v caddy-data:/data \
  ghcr.io/cdrobey/caddy-secure/caddy-cloudflare@sha256:<digest>
```

The container runs as non-root and listens on 8080/8443. Map host ports 80 and 443 onto those.

## Verify

The workflow's job summary prints the digest. Then run:

```sh
brew install cosign gh
scripts/verify.sh ghcr.io/cdrobey/caddy-secure/caddy-cloudflare@sha256:<digest>
```

GHCR packages start private. Either `docker login ghcr.io` first, or make the package public under its *Package settings*.

## Alpine vs Chainguard: CVE comparison

[Dockerfile.alpine](Dockerfile.alpine) builds the same Caddy as the main [Dockerfile](Dockerfile): same versions, Caddyfile, non-root user and ports. Only the base image differs. The [compare-bases](.github/workflows/compare-bases.yml) workflow builds both, scans them, and writes a table to the job summary. It never gates or publishes.

[scripts/compare-images.py](scripts/compare-images.py) does the comparison, locally or in CI:

```sh
brew install grype syft
scripts/compare-images.py \
  alpine=registry:docker.io/library/alpine:3.25.0 \
  chainguard=registry:cgr.dev/chainguard/static:latest \
  ours=registry:ghcr.io/cdrobey/caddy-secure/caddy-cloudflare@sha256:<digest>
```

How to read the numbers:

- **CVEs are counted by unique ID.** Alpine builds `busybox`, `busybox-binsh` and `ssl_client` from one source, so grype reports each busybox CVE three times.
- **OS-package CVEs** come from the base image. This is the number Chainguard changes.
- **Go-module CVEs** are in the Caddy binary and are the same on any base. You fix them by bumping Caddy or its dependencies, not by changing the base.

## Bumping Caddy

Edit `CADDY_VERSION` / `CLOUDFLARE_DNS_VERSION` / `XCADDY_VERSION` in the Dockerfile and open a PR. The scan gate and smoke test run before anything is published.
