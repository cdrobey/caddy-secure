# syntax=docker/dockerfile:1

# Caddy + Cloudflare DNS plugin, built from source with xcaddy on Chainguard
# images. Base images are pinned by digest (Dependabot bumps them); tool and
# module versions are pinned via ARGs so the build is reproducible.

# ---- build stage: Chainguard Go toolchain, cross-compiles natively ----------
FROM --platform=$BUILDPLATFORM cgr.dev/chainguard/go:latest@sha256:9627260e1270e26bb6b786a4a203dee47fd58092ea11f84ff7d92ebf6d8ba3cd AS build

ARG XCADDY_VERSION=v0.4.7
ARG CADDY_VERSION=v2.11.9
ARG CLOUDFLARE_DNS_VERSION=v0.2.4
# Caddy v2.11.9 pins dependency versions with fixed High CVEs
# (GO-2026-6865, GO-2026-6860). Bump them at build time; drop these once
# upstream Caddy picks up the fixes.
ARG COMPRESS_VERSION=v1.20.2
ARG XNET_VERSION=v0.62.0
ARG TARGETOS
ARG TARGETARCH

USER root
# xcaddy already builds with -trimpath and -ldflags "-w -s" by default.
ENV CGO_ENABLED=0 \
    GOBIN=/usr/local/bin

RUN go install github.com/caddyserver/xcaddy/cmd/xcaddy@${XCADDY_VERSION}

# xcaddy honours GOOS/GOARCH, so arm64 builds on an amd64 runner need no QEMU.
RUN GOOS=${TARGETOS} GOARCH=${TARGETARCH} xcaddy build ${CADDY_VERSION} \
      --with github.com/caddy-dns/cloudflare@${CLOUDFLARE_DNS_VERSION} \
      --replace github.com/klauspost/compress=github.com/klauspost/compress@${COMPRESS_VERSION} \
      --replace golang.org/x/net=golang.org/x/net@${XNET_VERSION} \
      --output /out/caddy

# The runtime image has no shell, so writable dirs are prepared here.
RUN mkdir -p /out/config /out/data

# ---- runtime stage: Chainguard static (no shell, no package manager) --------
FROM cgr.dev/chainguard/static:latest@sha256:218b3cb8fca3cd3a092905bf31228eaa4f1f9e5c3034ebfb3939e2661b2fec44

ARG CADDY_VERSION=v2.11.9
LABEL org.opencontainers.image.title="caddy-cloudflare" \
      org.opencontainers.image.description="Caddy ${CADDY_VERSION} with the Cloudflare DNS plugin on Chainguard static" \
      org.opencontainers.image.source="https://github.com/cdrobey/caddy-secure" \
      org.opencontainers.image.licenses="Apache-2.0"

COPY --from=build /out/caddy /usr/bin/caddy
COPY --from=build --chown=65532:65532 /out/config /config
COPY --from=build --chown=65532:65532 /out/data /data
COPY Caddyfile /etc/caddy/Caddyfile

# Caddy keeps certs/ACME state in XDG dirs; point them at writable paths.
ENV XDG_CONFIG_HOME=/config \
    XDG_DATA_HOME=/data

# Non-root (nonroot uid from the static base). Listen on unprivileged ports;
# map 80/443 -> 8080/8443 at runtime.
USER 65532:65532
EXPOSE 8080 8443

ENTRYPOINT ["/usr/bin/caddy"]
CMD ["run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
