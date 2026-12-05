#!/usr/bin/env bash
# Verify a published image the way a consumer would.
# Usage: scripts/verify.sh ghcr.io/cdrobey/caddy-secure/caddy-cloudflare@sha256:<digest>
# Needs: cosign, gh (and `docker login ghcr.io` if the package is private).
set -euo pipefail

REF="${1:?usage: $0 <image@sha256:digest>}"
[[ "$REF" == *@sha256:* ]] || { echo "pass an image reference by digest (@sha256:...)" >&2; exit 2; }

REPO="${REPO:-cdrobey/caddy-secure}"
IDENTITY="https://github.com/${REPO}/.github/workflows/build-caddy.yml@refs/heads/main"
ISSUER="https://token.actions.githubusercontent.com"

echo "==> cosign signature (keyless, identity: ${IDENTITY})"
cosign verify "$REF" --certificate-identity "$IDENTITY" --certificate-oidc-issuer "$ISSUER" \
  | python3 -m json.tool | head -40

echo "==> SBOM attestation (SPDX)"
cosign verify-attestation "$REF" --type spdxjson \
  --certificate-identity "$IDENTITY" --certificate-oidc-issuer "$ISSUER" > /dev/null
echo "SBOM attestation verified"

echo "==> SLSA build provenance (GitHub attestation)"
gh attestation verify "oci://${REF}" --repo "$REPO"
