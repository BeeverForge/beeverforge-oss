# The Temporal worker image (ADR-0001 D-16). Unlike the sandbox image, the worker only
# ORCHESTRATES — it never runs the project's build/test — so it needs just Python + the
# platform's runtime extra (temporalio + boto3), not the heavy toolchain. Small + fast.
#
#   docker build -f docker/worker.Dockerfile -t beeverforge-worker .
#
# In prod this runs as an ECS service that ASSUMES the beeverforge-worker IAM role (see
# infra/terraform/worker.tf), so its AWS creds auto-refresh — never static/expiring.
# Temporal connection (TEMPORAL_ADDRESS / TEMPORAL_NAMESPACE + TLS for Temporal Cloud)
# and the BEEVERFORGE_FARGATE_* config are injected as env at deploy time.
# Default ARM64 (Graviton — cheaper) for the worker/panel on Fargate. Override to
# linux/amd64 for App Runner, which doesn't support ARM:
#   docker build --platform linux/amd64 ...
# Platform: NOT pinned. `infra/deploy.sh` passes `--platform` explicitly for the cloud
# (arm64 for Fargate, amd64 for the panel), so a hard-coded FROM platform bought that build
# nothing and cost everyone else the ability to build at all — both prospect stacks run x86
# Linux. Left unpinned, Docker builds natively for whatever machine runs it, and an explicit
# --platform still wins. (C-13)
# The compose and buildx releases the worker carries (#753): global, so the stage that downloads
# them and the stage that checks them read one value.
ARG COMPOSE_VERSION=v5.8.1
ARG BUILDX_VERSION=v0.39.1

# ── the harness toolbox (ADR-0037 D2) ───────────────────────────────────────────────────────────
#
# A separate stage so ~800 MB of npm scratch never lands in the shipped layer: only the assembled
# toolbox is copied forward.
#
# WHY THIS EXISTS. Under D1 the box is built from the CLIENT's image, so the harness cannot live in
# it — we do not control that image and will not ask a client to rebuild theirs when we pin a new
# agent CLI. The harness ships here instead, and is mounted read-only into every box.
#
# WHY ALL OF THEM. The product owner, asked whether to carry one or all: *"all of them, for
# certain — 800MB or 10GB is a cheap price for the benefit."* Carrying them all is what makes `harness: {executor: codex,
# reviewer: claude_code}` pure configuration — rotating between harnesses, or mixing them per role,
# never touches an image. Carrying one would put a rebuild between a client and a decision they are
# entitled to change on a Tuesday. `opencode` joined as the fourth for the axis's other half: it is
# the one that reaches Bedrock, Azure/Foundry, Vertex or any OpenAI-compatible endpoint by changing
# `model:` alone, so "which provider serves this client" stops needing a different harness.
#
# WHY NODE COMES TOO, and this is a correction to the first draft of the ADR: only `claude` is a
# self-contained native. `codex`'s npm entry is a `#!/usr/bin/env node` shim over a vendored binary,
# and `kimi` is an ESM bundle with no native at all. Measured, not assumed. Choosing per harness
# would give a toolbox that works for two and silently not the third, so all three go through the
# runtime that ships beside them — at ~50 MB it is noise next to the harnesses.
#
# THAT RUNTIME IS THE PINNED RELEASE, NOT A NODE IMAGE (#754). The stage was `FROM node:20-slim`, a
# floating tag carrying a second Node beside the worker's; `docker/install-node.sh` installs the one
# pinned, checksum-verified release every image runs. Debian bookworm, as node:20-slim was, so
# `rg` below is the same build and the toolbox asks no more of a client's libc than it did.
# The node itself, measured with `objdump -T` (2026-11-29): v24.22.3 needs GLIBC_2.28 and
# GLIBCXX_3.4.21, as v20.20.2 did, and CXXABI_1.3.11 (GCC 7's libstdc++) where v20 needed 1.3.9.
FROM debian:bookworm-slim AS toolbox

ARG HARNESS_CLAUDE=@anthropic-ai/claude-code@2.1.328
ARG HARNESS_CODEX=@openai/codex@0.146.0
ARG HARNESS_KIMI=@moonshot-ai/kimi-code@0.31.1
ARG HARNESS_OPENCODE=1.18.13

# ── A ROOT CA THIS DEPLOYMENT'S NETWORK REQUIRES — empty in this repository ──────────────────
# An organisation that terminates outbound HTTPS (Zscaler, Netskope, a corporate proxy) presents a
# certificate signed by a root no public image ships. `apt` survives it — Debian's mirrors are
# plain HTTP — so the build dies on the SECOND network instruction and reads like a broken package
# rather than a broken trust store:
#
#     pip install uv → SSLError(CERTIFICATE_VERIFY_FAILED): unable to get local issuer certificate
#
# WITH NO `.crt` IN `docker/extra-ca/` THIS IS A NO-OP, which is the property that matters: the
# public build stays what it was and nobody opts out of anything. That directory is COMMITTED
# (with its README) rather than made optional, because `COPY docker/extra-c[a]` — the trick
# `COPY addon[s]` uses one level up — does NOT tolerate a missing NESTED directory: BuildKit
# answers `lstat /docker: no such file or directory`. Measured 2026-08-27, both forms.
#
# `/etc/npmrc` and `/etc/pip.conf` rather than `npm config set` and `PIP_CERT`: a file can be
# written before either tool is installed — which is the whole point, since this block has to run
# BEFORE the installs it exists to make possible — and a file that was never written is a
# stronger no-op than an environment variable that is always set to something.#
# THREE npmrc PATHS AND NOT ONE, because npm's global config is `$PREFIX/etc/npmrc` and the prefix
# depends on where npm came from. Measured, after this block was written with `/etc/npmrc` alone
# and the worker's toolbox stage then died on `UNABLE_TO_GET_ISSUER_CERT_LOCALLY`:
#
#     python:3.12-slim (npm from Debian's apt) → globalconfig /etc/npmrc
#     node:20-slim     (the official image)    → globalconfig /usr/local/etc/npmrc
#
# (Measured before #754. Every image now runs the nodejs.org release under /usr/local, whose
# globalconfig is /usr/local/etc/npmrc; `NODE_EXTRA_CA_CERTS` below does not depend on it.)
#
# The base image passed on a coincidence of layout rather than on the block being right, which is
# the worst way for a fix to look correct. `pip` needs no such care: `/etc/pip.conf` IS its global
# file on Linux, wherever pip came from.
COPY docker/extra-ca/ /tmp/extra-ca/
RUN set -eu; \
    mkdir -p /usr/local/share/beeverforge; \
    : > /usr/local/share/beeverforge/extra-ca.crt; \
    if ls /tmp/extra-ca/*.crt >/dev/null 2>&1; then \
      command -v update-ca-certificates >/dev/null 2>&1 || { \
        apt-get update && apt-get install -y --no-install-recommends ca-certificates \
        && rm -rf /var/lib/apt/lists/* ; }; \
      cp /tmp/extra-ca/*.crt /usr/local/share/ca-certificates/; \
      update-ca-certificates; \
      : "THE STORE AND THE EXTRAS, NOT THE EXTRAS ALONE (review of #124). Extras-only is correct"\
        "only if the harness runtime EXTENDS its roots with this file, and the sentence"\
        "asserting that is a measurement taken with node — which is the very divergence this"\
        "change exists because of. If that runtime REPLACES instead, an enterprise behind an"\
        "inspecting proxy gets an agent trusting only the corp CA and unable to reach the API:"\
        "the same outage, on the path a paying customer is most likely to be on. Concatenating"\
        "both makes the file correct under either semantics and gives the two branches one"\
        "shape. The corp cert appears twice — update-ca-certificates above already merged it"\
        "into the store — and a duplicate in a PEM bundle costs nothing."; \
      cat /etc/ssl/certs/ca-certificates.crt /tmp/extra-ca/*.crt \
        > /usr/local/share/beeverforge/extra-ca.crt; \
      printf '[global]\ncert = /etc/ssl/certs/ca-certificates.crt\n' > /etc/pip.conf; \
      echo "extra CA trusted: $(ls /tmp/extra-ca/*.crt)"; \
    else \
      : "A VALID PEM, NEVER AN EMPTY FILE (#122). This branch used to leave extra-ca.crt at" \
        "zero bytes while ENV NODE_EXTRA_CA_CERTS below pointed at it — and the comment there" \
        "called that a no-op, on a measurement taken with node, which says nothing about an" \
        "empty file. The harness ships its OWN runtime, linked against BoringSSL, and that one" \
        "treats an empty PEM as a load failure: every agent call on the published images died" \
        "with 'API Error: Unable to connect to API (FailedToOpenSocket)' behind a warning that" \
        "said it was merely 'ignoring' the file. Copying the system store keeps the variable" \
        "always set and always valid, and EXTENDING node's roots with roots it already has is" \
        "the no-op the comment intended."; \
      [ -s /etc/ssl/certs/ca-certificates.crt ] || { \
        apt-get update && apt-get install -y --no-install-recommends ca-certificates \
        && rm -rf /var/lib/apt/lists/* ; }; \
      cp /etc/ssl/certs/ca-certificates.crt /usr/local/share/beeverforge/extra-ca.crt; \
      echo "no extra CA supplied (docker/extra-ca holds no .crt) — extra-ca.crt is a copy of the system store, so NODE_EXTRA_CA_CERTS stays a valid no-op"; \
    fi; \
    rm -rf /tmp/extra-ca

# NODE, AND THE ONE MECHANISM `--prefix` CANNOT MOVE. This file is ALWAYS created and — since
# #122 — always a VALID PEM: the system trust store when the deployment supplied nothing, that
# store plus the extras when it did. The variable is therefore always set and always loadable.
#
# IT USED TO BE CREATED EMPTY, on the measurement "node warns on a MISSING extra-certs file on
# every invocation and says nothing about an empty one (measured, both)". That measurement was
# taken with `node` and is true of it. The HARNESS ships its own runtime, linked against
# BoringSSL, and that one refuses an empty PEM outright — so on the published v0.2.0 images every
# agent call died with `API Error: Unable to connect to API (FailedToOpenSocket)`, behind a
# warning that said it was merely *ignoring* the file. A measurement is only as good as the
# interpreter it was taken in, and this block feeds three of them.
#
# IT REPLACED AN npmrc, AND THE REASON IS THE WHOLE TRAP. npm's global config is `$PREFIX/etc/npmrc`
# and `--prefix` REDEFINES that prefix, so `npm install -g --prefix /toolbox/pkg` — the worker's own
# toolbox line — reads `/toolbox/pkg/etc/npmrc` and no file this block could have written. The first
# fix wrote `/etc/npmrc`, which is where Debian's npm looks, so the base image built green while the
# toolbox stage died on UNABLE_TO_GET_ISSUER_CERT_LOCALLY; the second wrote three prefixes and died
# the same way, because the one that mattered is chosen by the caller. `NODE_EXTRA_CA_CERTS` is read
# by node itself, so npm inherits it whatever prefix it is handed — and it EXTENDS node's roots
# rather than replacing them, which is why it can be set unconditionally.
ENV NODE_EXTRA_CA_CERTS=/usr/local/share/beeverforge/extra-ca.crt

# ── WHERE `apt` FETCHES FROM — Debian's own mirror unless a deployment says otherwise ────────
# `DEBIAN_MIRROR` is empty here and the sed is then a no-op: the public build fetches exactly
# where it always did.
#
# IT EXISTS BECAUSE PORT 80 IS NOT UNIVERSALLY REACHABLE, and the way it fails is expensive.
# Debian's sources are plain HTTP by design (apt verifies signatures, so the transport need not be
# private), and a corporate network that inspects 443 while throttling 80 lets `apt-get update`
# succeed, streams most of the archive, and then drops the connection part way through the
# install:
#
#     E: Failed to fetch http://deb.debian.org/…/npm_9.2.0~ds1-3_all.deb
#        Unable to connect to deb.debian.org:http [IP: 146.75.90.132 80]
#
# Measured twice at the same point, ~136 MB in (Debian trixie packages `npm` with several hundred
# node-* dependencies), then measured again with `https://deb.debian.org` — the identical install
# completed in 156 seconds. A mirror of your own works the same way.
#
# ORDER: THIS FOLLOWS THE CA BLOCK AND MUST. An https mirror cannot be verified by an image that
# does not yet trust the root its proxy presents, and the failure is not "TLS refused" — apt
# reports no package lists at all and every install then says `E: Unable to locate package git`,
# which reads like a broken mirror rather than a missing certificate. Measured, in that order,
# 2026-08-27. A guard asserts the ordering so it cannot be reversed by a tidy-up.
ARG DEBIAN_MIRROR=""
RUN set -eu; \
    if [ -n "${DEBIAN_MIRROR}" ]; then \
      sed -i "s|http://deb.debian.org|${DEBIAN_MIRROR}|g" \
        /etc/apt/sources.list.d/debian.sources /etc/apt/sources.list 2>/dev/null || true; \
      echo "apt fetches from ${DEBIAN_MIRROR}"; \
    else \
      echo "apt fetches from Debian's own mirror over http (set DEBIAN_MIRROR to change it)"; \
    fi

# The pinned Node (#754): `curl` fetches it, and `rg` is opencode's one runtime dependency.
ARG TARGETARCH
ARG NODE_DIST=https://nodejs.org/dist
COPY docker/install-node.sh /tmp/install-node.sh
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl ripgrep \
    && rm -rf /var/lib/apt/lists/*
RUN sh /tmp/install-node.sh /usr/local && rm /tmp/install-node.sh

RUN npm install -g --prefix /toolbox/pkg "$HARNESS_CLAUDE" "$HARNESS_CODEX" "$HARNESS_KIMI"

# The Node runtime the wrappers below invoke by absolute path, and `rg`. They live here rather
# than being expected of the CLIENT's image for the same reason the harnesses do — we do not
# control that image (ADR-0037 D1).
RUN mkdir -p /toolbox/runtime/bin \
 && cp "$(command -v node)" /toolbox/runtime/bin/node \
 && cp "$(command -v rg)" /toolbox/runtime/bin/rg

# OPENCODE IS INSTALLED BY ITS PLATFORM PACKAGE, NOT BY THE META-PACKAGE, and that is deliberate.
# `opencode-ai`'s `bin/opencode.exe` ships as a SHELL STUB that only prints "postinstall was not
# run"; a real binary appears solely as a side effect of `postinstall.mjs`. So the usual hardening
# reflex — `npm ci --ignore-scripts` — would produce a toolbox that builds green, stamps `opencode`
# as present, passes a `--version` smoke test with an error message, and fails every real run.
#
# Worse, that postinstall chooses the artefact from the BUILD MACHINE: it reads `/proc/cpuinfo` for
# AVX2 and `ldd --version` for musl. The libc half matches how this toolbox is already built (one
# image per variant), but AVX2 is invisible to the variant stamp — a toolbox built on a modern
# builder would take the AVX2 binary and SIGILL on an older host, which the OSS `docker compose`
# distribution makes a real target rather than a hypothetical one. Pinning `-baseline` on x64 costs
# nothing measurable for a CLI that spends its life waiting on a model, and removes the coupling.
RUN set -eu; \
    arch="${TARGETARCH:-$(uname -m)}"; \
    case "$arch" in \
      amd64|x86_64) pkg=opencode-linux-x64-baseline ;; \
      arm64|aarch64) pkg=opencode-linux-arm64 ;; \
      *) echo "no opencode build for arch '$arch'" >&2; exit 1 ;; \
    esac; \
    npm install -g --prefix /toolbox/pkg "$pkg@$HARNESS_OPENCODE"; \
    printf '#!/bin/sh\nPATH=/opt/beeverforge-toolbox/runtime/bin:$PATH\nexport PATH\nexec /opt/beeverforge-toolbox/pkg/lib/node_modules/%s/bin/opencode "$@"\n' \
      "$pkg" > /toolbox/opencode; \
    chmod 0755 /toolbox/opencode

# One entry per harness at the TOP of the toolbox, which is what `harness_path()` names. `claude`
# is the native ELF, linked straight through. The other two are wrappers that give BOTH halves
# absolutely — the runtime and the script — because the whole point of D2a is that nothing is found
# via PATH inside an image whose /etc/profile we did not write.
RUN set -eu; \
    ln -s /opt/beeverforge-toolbox/pkg/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe \
          /toolbox/claude; \
    for h in codex:@openai/codex/bin/codex.js kimi:@moonshot-ai/kimi-code/dist/main.mjs; do \
      name="${h%%:*}"; script="${h#*:}"; \
      printf '#!/bin/sh\nexec /opt/beeverforge-toolbox/runtime/bin/node /opt/beeverforge-toolbox/pkg/lib/node_modules/%s "$@"\n' \
        "$script" > "/toolbox/$name"; \
      chmod 0755 "/toolbox/$name"; \
    done


# ── the compose plugin a preview runs through (ADR-0050, #265), and the buildx it builds with ────
# PINNED because a preview's shape is read by it (`docker compose config`) and admitted against the
# canonical form THIS version writes — the fixtures under tests/fixtures/preview were recorded with
# it, and a newer plugin's keys are refused until admission has a line for them. The same compose
# version `docker/cli.Dockerfile` copies.
#
# COMPOSE v5, AND BUILDX WITH IT (#753). v2.32.4 carried about 60 known high and critical findings
# in its Go modules and runtime (grpc, the Go stdlib, containerd, buildkit, x/crypto…), and no v2
# release fixes them all. v5 is the maintained line, and it removed compose's internal builder:
# `up --build` hands the build to Docker Bake, which is the buildx plugin. So both come, and a
# preview's `build:` now builds through buildx's `docker` driver on the same daemon. Re-recording
# every fixture with v5.8.1 gave documents identical to v2.32.4's.
#
# THE OFFICIAL STATIC DOWNLOADS, EACH CHECKED AGAINST THE SHA-256 ITS RELEASE PUBLISHES
# (`checksums.txt`), for both platforms: BuildKit refuses an `ADD --checksum` whose bytes differ.
# Both platforms are fetched into this stage and the final stage copies its own `TARGETARCH`'s.
# Bumping either is its version and its two digests.
FROM scratch AS compose-plugin
ARG COMPOSE_VERSION
ARG BUILDX_VERSION
ADD --chmod=0755 --checksum=sha256:cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359 \
    https://github.com/docker/compose/releases/download/${COMPOSE_VERSION}/docker-compose-linux-x86_64 \
    /amd64/docker-compose
ADD --chmod=0755 --checksum=sha256:e169103deb35aa6633a78eca0a2a0658275d573dd689a33c839c71badfa00cce \
    https://github.com/docker/compose/releases/download/${COMPOSE_VERSION}/docker-compose-linux-aarch64 \
    /arm64/docker-compose
ADD --chmod=0755 --checksum=sha256:903090816da68f8bc1a2ff5346dd163a5adacfce4548d003c75df42cd47a9bf4 \
    https://github.com/docker/buildx/releases/download/${BUILDX_VERSION}/buildx-${BUILDX_VERSION}.linux-amd64 \
    /amd64/docker-buildx
ADD --chmod=0755 --checksum=sha256:05c88e0f9152825e609a1cdb391faf14d5f94d23d071eaecb87bae69d98da8b8 \
    https://github.com/docker/buildx/releases/download/${BUILDX_VERSION}/buildx-${BUILDX_VERSION}.linux-arm64 \
    /arm64/docker-buildx


FROM python:3.12-slim

# The assembled toolbox, baked where `beeverforge.runtime.toolbox.populate()` looks for it. It is copied
# from here into a docker VOLUME on the worker's first boot — never mounted from this path, because
# a `-v` issued by a containerised worker is resolved by the HOST daemon, where this path does not
# exist, and Docker would create an empty directory rather than fail.
COPY --from=toolbox /toolbox /opt/beeverforge-toolbox-src

# ── A ROOT CA THIS DEPLOYMENT'S NETWORK REQUIRES — empty in this repository ──────────────────
# An organisation that terminates outbound HTTPS (Zscaler, Netskope, a corporate proxy) presents a
# certificate signed by a root no public image ships. `apt` survives it — Debian's mirrors are
# plain HTTP — so the build dies on the SECOND network instruction and reads like a broken package
# rather than a broken trust store:
#
#     pip install uv → SSLError(CERTIFICATE_VERIFY_FAILED): unable to get local issuer certificate
#
# WITH NO `.crt` IN `docker/extra-ca/` THIS IS A NO-OP, which is the property that matters: the
# public build stays what it was and nobody opts out of anything. That directory is COMMITTED
# (with its README) rather than made optional, because `COPY docker/extra-c[a]` — the trick
# `COPY addon[s]` uses one level up — does NOT tolerate a missing NESTED directory: BuildKit
# answers `lstat /docker: no such file or directory`. Measured 2026-08-27, both forms.
#
# `/etc/npmrc` and `/etc/pip.conf` rather than `npm config set` and `PIP_CERT`: a file can be
# written before either tool is installed — which is the whole point, since this block has to run
# BEFORE the installs it exists to make possible — and a file that was never written is a
# stronger no-op than an environment variable that is always set to something.#
# THREE npmrc PATHS AND NOT ONE, because npm's global config is `$PREFIX/etc/npmrc` and the prefix
# depends on where npm came from. Measured, after this block was written with `/etc/npmrc` alone
# and the worker's toolbox stage then died on `UNABLE_TO_GET_ISSUER_CERT_LOCALLY`:
#
#     python:3.12-slim (npm from Debian's apt) → globalconfig /etc/npmrc
#     node:20-slim     (the official image)    → globalconfig /usr/local/etc/npmrc
#
# (Measured before #754. Every image now runs the nodejs.org release under /usr/local, whose
# globalconfig is /usr/local/etc/npmrc; `NODE_EXTRA_CA_CERTS` below does not depend on it.)
#
# The base image passed on a coincidence of layout rather than on the block being right, which is
# the worst way for a fix to look correct. `pip` needs no such care: `/etc/pip.conf` IS its global
# file on Linux, wherever pip came from.
COPY docker/extra-ca/ /tmp/extra-ca/
RUN set -eu; \
    mkdir -p /usr/local/share/beeverforge; \
    : > /usr/local/share/beeverforge/extra-ca.crt; \
    if ls /tmp/extra-ca/*.crt >/dev/null 2>&1; then \
      command -v update-ca-certificates >/dev/null 2>&1 || { \
        apt-get update && apt-get install -y --no-install-recommends ca-certificates \
        && rm -rf /var/lib/apt/lists/* ; }; \
      cp /tmp/extra-ca/*.crt /usr/local/share/ca-certificates/; \
      update-ca-certificates; \
      : "THE STORE AND THE EXTRAS, NOT THE EXTRAS ALONE (review of #124). Extras-only is correct"\
        "only if the harness runtime EXTENDS its roots with this file, and the sentence"\
        "asserting that is a measurement taken with node — which is the very divergence this"\
        "change exists because of. If that runtime REPLACES instead, an enterprise behind an"\
        "inspecting proxy gets an agent trusting only the corp CA and unable to reach the API:"\
        "the same outage, on the path a paying customer is most likely to be on. Concatenating"\
        "both makes the file correct under either semantics and gives the two branches one"\
        "shape. The corp cert appears twice — update-ca-certificates above already merged it"\
        "into the store — and a duplicate in a PEM bundle costs nothing."; \
      cat /etc/ssl/certs/ca-certificates.crt /tmp/extra-ca/*.crt \
        > /usr/local/share/beeverforge/extra-ca.crt; \
      printf '[global]\ncert = /etc/ssl/certs/ca-certificates.crt\n' > /etc/pip.conf; \
      echo "extra CA trusted: $(ls /tmp/extra-ca/*.crt)"; \
    else \
      : "A VALID PEM, NEVER AN EMPTY FILE (#122). This branch used to leave extra-ca.crt at" \
        "zero bytes while ENV NODE_EXTRA_CA_CERTS below pointed at it — and the comment there" \
        "called that a no-op, on a measurement taken with node, which says nothing about an" \
        "empty file. The harness ships its OWN runtime, linked against BoringSSL, and that one" \
        "treats an empty PEM as a load failure: every agent call on the published images died" \
        "with 'API Error: Unable to connect to API (FailedToOpenSocket)' behind a warning that" \
        "said it was merely 'ignoring' the file. Copying the system store keeps the variable" \
        "always set and always valid, and EXTENDING node's roots with roots it already has is" \
        "the no-op the comment intended."; \
      [ -s /etc/ssl/certs/ca-certificates.crt ] || { \
        apt-get update && apt-get install -y --no-install-recommends ca-certificates \
        && rm -rf /var/lib/apt/lists/* ; }; \
      cp /etc/ssl/certs/ca-certificates.crt /usr/local/share/beeverforge/extra-ca.crt; \
      echo "no extra CA supplied (docker/extra-ca holds no .crt) — extra-ca.crt is a copy of the system store, so NODE_EXTRA_CA_CERTS stays a valid no-op"; \
    fi; \
    rm -rf /tmp/extra-ca

# NODE, AND THE ONE MECHANISM `--prefix` CANNOT MOVE. This file is ALWAYS created and — since
# #122 — always a VALID PEM: the system trust store when the deployment supplied nothing, that
# store plus the extras when it did. The variable is therefore always set and always loadable.
#
# IT USED TO BE CREATED EMPTY, on the measurement "node warns on a MISSING extra-certs file on
# every invocation and says nothing about an empty one (measured, both)". That measurement was
# taken with `node` and is true of it. The HARNESS ships its own runtime, linked against
# BoringSSL, and that one refuses an empty PEM outright — so on the published v0.2.0 images every
# agent call died with `API Error: Unable to connect to API (FailedToOpenSocket)`, behind a
# warning that said it was merely *ignoring* the file. A measurement is only as good as the
# interpreter it was taken in, and this block feeds three of them.
#
# IT REPLACED AN npmrc, AND THE REASON IS THE WHOLE TRAP. npm's global config is `$PREFIX/etc/npmrc`
# and `--prefix` REDEFINES that prefix, so `npm install -g --prefix /toolbox/pkg` — the worker's own
# toolbox line — reads `/toolbox/pkg/etc/npmrc` and no file this block could have written. The first
# fix wrote `/etc/npmrc`, which is where Debian's npm looks, so the base image built green while the
# toolbox stage died on UNABLE_TO_GET_ISSUER_CERT_LOCALLY; the second wrote three prefixes and died
# the same way, because the one that mattered is chosen by the caller. `NODE_EXTRA_CA_CERTS` is read
# by node itself, so npm inherits it whatever prefix it is handed — and it EXTENDS node's roots
# rather than replacing them, which is why it can be set unconditionally.
ENV NODE_EXTRA_CA_CERTS=/usr/local/share/beeverforge/extra-ca.crt

# ── WHERE `apt` FETCHES FROM — Debian's own mirror unless a deployment says otherwise ────────
# `DEBIAN_MIRROR` is empty here and the sed is then a no-op: the public build fetches exactly
# where it always did.
#
# IT EXISTS BECAUSE PORT 80 IS NOT UNIVERSALLY REACHABLE, and the way it fails is expensive.
# Debian's sources are plain HTTP by design (apt verifies signatures, so the transport need not be
# private), and a corporate network that inspects 443 while throttling 80 lets `apt-get update`
# succeed, streams most of the archive, and then drops the connection part way through the
# install:
#
#     E: Failed to fetch http://deb.debian.org/…/npm_9.2.0~ds1-3_all.deb
#        Unable to connect to deb.debian.org:http [IP: 146.75.90.132 80]
#
# Measured twice at the same point, ~136 MB in (Debian trixie packages `npm` with several hundred
# node-* dependencies), then measured again with `https://deb.debian.org` — the identical install
# completed in 156 seconds. A mirror of your own works the same way.
#
# ORDER: THIS FOLLOWS THE CA BLOCK AND MUST. An https mirror cannot be verified by an image that
# does not yet trust the root its proxy presents, and the failure is not "TLS refused" — apt
# reports no package lists at all and every install then says `E: Unable to locate package git`,
# which reads like a broken mirror rather than a missing certificate. Measured, in that order,
# 2026-08-27. A guard asserts the ordering so it cannot be reversed by a tidy-up.
ARG DEBIAN_MIRROR=""
RUN set -eu; \
    if [ -n "${DEBIAN_MIRROR}" ]; then \
      sed -i "s|http://deb.debian.org|${DEBIAN_MIRROR}|g" \
        /etc/apt/sources.list.d/debian.sources /etc/apt/sources.list 2>/dev/null || true; \
      echo "apt fetches from ${DEBIAN_MIRROR}"; \
    else \
      echo "apt fetches from Debian's own mirror over http (set DEBIAN_MIRROR to change it)"; \
    fi

# `tini` is the init the ENTRYPOINT below runs (#532).
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates tini \
    && mkdir -p -m 755 /etc/apt/keyrings \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
       -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
       > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update && apt-get install -y --no-install-recommends gh \
    && rm -rf /var/lib/apt/lists/*

# OCR (#337), OPTIONAL (#755): `tesseract` reads a scanned PDF's pages and `pdftoppm` (poppler)
# renders them, in the languages the documents are written in — Portuguese and English here,
# `BEEVERFORGE_OCR_LANGS` to choose among what is installed. Without them every scanned PDF a
# client sends was unreadable, and with them every image carried their packages whether or not a
# deployment ever read one, adding size and vulnerability-scan findings.
#
# ON BY DEFAULT, so an installation that upgrades reads scanned PDFs as it did before; `OCR=false`
# leaves the four packages out. Without them the text layer still reads text PDFs, and a scanned
# one is recorded as "OCR not available: tesseract is not installed on this machine"
# (`adapters/extract/pdf.py`). Only `true` and `false` are accepted, so a typo fails the build
# rather than silently choosing a variant.
ARG OCR=true
RUN set -eu; \
    case "$OCR" in \
      true) \
        apt-get update \
        && apt-get install -y --no-install-recommends \
             tesseract-ocr tesseract-ocr-por tesseract-ocr-eng poppler-utils \
        && rm -rf /var/lib/apt/lists/* ;; \
      false) \
        echo "OCR not installed: a scanned PDF reports OCR unavailable" ;; \
      *) \
        echo "OCR=$OCR is not true or false" >&2; \
        exit 1 ;; \
    esac

# NODE IS THE PINNED RELEASE, NOT DEBIAN'S (#754). Debian's `nodejs` and `npm` brought `libnode*`
# and several hundred `node-*` modules, where a scan found many HIGH findings and one CRITICAL,
# most with no fix published. The preflight `claude` below needs A Node and nothing of Debian's;
# `docker/install-node.sh` installs the one release, checked against its pinned SHA-256, that the
# toolbox above and the sandbox's base run too.
ARG TARGETARCH
ARG NODE_DIST=https://nodejs.org/dist
COPY docker/install-node.sh /tmp/install-node.sh
RUN sh /tmp/install-node.sh /usr/local && rm /tmp/install-node.sh

# THE DOCKER CLIENT, and only the client. `ContainerSandbox` shells out to `docker` to start the
# box as a SIBLING container on the host's daemon, through the mounted socket — so the worker needs
# the binary that talks to that socket, and needs no daemon of its own.
#
# It was missing, and the shape of the failure is the point: `docker compose up` came up green,
# every service healthy, and every job would have died on "docker: not found" at the first ticket.
# `beeverforge doctor` did catch it and then gave the WRONG remedy — its probe runs `docker info`, which
# fails identically whether the daemon is down or the client is absent, so it said "start Docker
# Desktop" to somebody whose Docker was running perfectly. A check that cannot tell those apart
# sends people to fix the wrong thing, which is worse than not checking.
RUN install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
    && chmod a+r /etc/apt/keyrings/docker.asc \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
       > /etc/apt/sources.list.d/docker.list \
    && apt-get update && apt-get install -y --no-install-recommends docker-ce-cli \
    && rm -rf /var/lib/apt/lists/*

# AND THE COMPOSE PLUGIN, where the client looks for it. A preview of the product is the client's
# own compose file, read and run through the reference implementation — `docker compose config` to
# canonicalise it, `up`/`ps`/`exec`/`logs`/`down` to run it — on the host's daemon, through the same
# socket the box uses. Without it every preview answers "the compose plugin is not usable".
#
# AND BUILDX, which compose v5 builds a `build:` section through (#753). The build fails here,
# rather than at a preview's first build, unless both plugins answer the pinned versions.
ARG TARGETARCH
ARG COMPOSE_VERSION
ARG BUILDX_VERSION
COPY --from=compose-plugin /${TARGETARCH}/docker-compose /usr/local/lib/docker/cli-plugins/docker-compose
COPY --from=compose-plugin /${TARGETARCH}/docker-buildx /usr/local/lib/docker/cli-plugins/docker-buildx
RUN set -eu; \
    compose="v$(docker compose version --short)"; \
    buildx="$(docker buildx version 2>&1)" || { \
      echo "docker buildx is not usable: $buildx" >&2; exit 1; }; \
    if [ "$compose" != "$COMPOSE_VERSION" ]; then \
      echo "docker compose answers $compose, not the pinned $COMPOSE_VERSION" >&2; exit 1; fi; \
    case "$buildx" in \
      "github.com/docker/buildx $BUILDX_VERSION "*) ;; \
      *) echo "docker buildx answers '$buildx', not the pinned $BUILDX_VERSION" >&2; exit 1 ;; \
    esac; \
    echo "compose $compose and buildx $BUILDX_VERSION, as pinned"

# The pre-flight sizer (ADR-0013 D2) runs a READ-ONLY agent pass on the worker, over its
# cached checkout — so the worker now carries the agent CLI. SAME pinned version as the
# sandbox base image (docker/base-python.Dockerfile) — drift between the two would create
# "works in preflight, breaks in execute" bugs.
RUN npm install -g @anthropic-ai/claude-code@2.1.328

# NO BUNDLED `tar` WITH A KNOWN HIGH FLAW THAT HAS A FIX npm CAN USE (#905): npm carries a copy of
# its own, and a harness in the toolbox copied above may. The script replaces the old ones and fails
# the build if one is left, so it runs after the last npm install.
COPY docker/replace-bundled-tar.sh /tmp/replace-bundled-tar.sh
RUN sh /tmp/replace-bundled-tar.sh / && rm /tmp/replace-bundled-tar.sh

# THE PRODUCT'S SEARCH BY MEANING, OUT OF THE BOX (#337). The local embedding row loads a model from
# a folder and never downloads one (`adapters/embed/local.py`), so the published image carries it:
# fetched HERE, at build time, at a pinned revision, and refused unless each of its three files'
# SHA-256 is the one the row pins (`PINNED` and `PINNED_WITH` in `adapters/embed/local.py`, held
# equal to these by a test) — the row hashes them again before it loads the model. Before its own layer and before the
# code, so a change of code never fetches half a gigabyte again. `EMBED_MODEL=potion-base-8M` is the
# small English one (30 MB); `none` bakes nothing, and the product's search runs by words — which
# `beeverforge doctor` then says.
ARG EMBED_MODEL=potion-multilingual-128M
RUN set -eu; \
    case "$EMBED_MODEL" in \
      potion-multilingual-128M) rev=73908c3438cf03b6a01bcb9611d62b23d0726f08; \
        pins="14b5eb39cb4ce5666da8ad1f3dc6be4346e9b2d601c073302fa0a31bf7943397 model.safetensors \
              19f1909063da3cfe3bd83a782381f040dccea475f4816de11116444a73e1b6a1 tokenizer.json \
              595e4cab2093732efd5dbe084fd5c1826b5eea693b73b4c1fd971672867d2e54 config.json" ;; \
      potion-base-8M) rev=bf8b056651a2c21b8d2565580b8569da283cab23; \
        pins="f65d0f325faadc1e121c319e2faa41170d3fa07d8c89abd48ca5358d9a223de2 model.safetensors \
              e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50 tokenizer.json \
              2a6ac0e9aaa356a68a5688070db78fc3a464fefe85d2f06a1905ce3718687553 config.json" ;; \
      none) echo "no embedding model baked in: the product's search runs by words"; exit 0 ;; \
      *) echo "EMBED_MODEL=$EMBED_MODEL is not a model this image pins" >&2; exit 1 ;; \
    esac; \
    dir="/opt/beeverforge-models/$EMBED_MODEL"; mkdir -p "$dir"; \
    for f in config.json tokenizer.json model.safetensors; do \
      curl -fsSL --retry 3 -o "$dir/$f" \
        "https://huggingface.co/minishlab/$EMBED_MODEL/resolve/$rev/$f"; \
    done; \
    cd "$dir" && printf '%s  %s\n' $pins | sha256sum -c -
ENV BEEVERFORGE_EMBED_MODEL=/opt/beeverforge-models/${EMBED_MODEL}

# Upgrade the inherited installer before it handles project dependencies (GHSA-qwm4-qh6w-59xr).
RUN python -m pip install --no-cache-dir pip==26.3.1

WORKDIR /opt/beeverforge
COPY pyproject.toml README.md LICENSE NOTICE ./
# THE LONG DESCRIPTION pyproject.toml DECLARES, AT THE PATH IT DECLARES IT (#368). Without it
# the backend warns and installs an empty description today; a newer one may refuse the build.
COPY docs/pypi.md ./docs/pypi.md
COPY beeverforge ./beeverforge
# OpenFactory 0.7's import name, which 0.7 add-ons import until 1.1 — a package pyproject.toml declares
COPY openfactory ./openfactory
# THE ADD-ON PACKAGES, BUILT HERE FROM THE SAME TREE — WHERE THE TREE HAS THEM. The cloud rows (the
# remote box, the metrics table, the session store, the token pool) and the chat rows (the channel,
# its notifier, the Telegram fallback) are `addons/beeverforge-aws` and `addons/beeverforge-slack`
# since 2026-08-26 — not extras of the core, and not rows in its tables. Their wheels carry the
# modules at their original paths, copied from `./beeverforge` at build time
# (`addons/overlay_build.py`), so this COPY has to come after the one above. A worker built WITH
# them serves `channel: slack` and `BEEVERFORGE_SANDBOX=fargate`; a worker built without them
# refuses both BY NAME, with the package to install — which is the public distribution's answer,
# not a broken one.
#
# BOTH HALVES ARE OPTIONAL, AND THAT IS THE WHOLE POINT OF THE SHAPE. `addons/` is a row of
# docs/STATUS.md's excluded-paths table, so the public repository does not have that directory —
# and a bare `COPY addons ./addons` there does not degrade, it ABORTS: `failed to compute cache
# key: "/addons": not found`. The command it aborts is the first one README.md gives a stranger
# (`docker compose --env-file .env.compose up -d --build`), so the published tree could not run its
# own first command (found 2026-08-26). `addon[s]` is the same optional glob the registry line
# below uses for `registry.yam[l]`: it copies the directory's contents when it is there and matches
# NOTHING, without erroring, when it is not.
#
# THE INSTALL IS A SCRIPT, NOT A SHELL LINE, so that a guard can RUN it instead of reading its
# shape. The loop that lived here was judged by "a glob is copied and an existence test stands
# somewhere in the instruction"; a reviewer swapped `[ -d "$p" ]` for `[ -f README.md ]` — always
# true, README.md is COPYied into this very WORKDIR — and 23 green guards shipped a public build
# that aborts (2026-08-26). `docker/install-addons.sh` states the behaviour instead, and
# `tests/test_the_public_cut_is_written_down.py` runs THIS instruction's own argument list in a
# planted tree with `addons/` and one without.
#
# `ingest` IS THE WORKER'S TOO (#269): the documents pass runs here, on the knowledge schedule,
# and without the extra every PDF of a product would be recorded as unreadable for want of a
# library. AND `embed` (#337): the library the baked model above is read with — without it the
# product's search runs by words, whatever model the image carries. OCR's binaries are installed
# above when `OCR` is `true` (the default), with the documents' languages.
COPY docker/install-addons.sh ./docker/install-addons.sh
COPY addon[s] ./addons
RUN sh docker/install-addons.sh '.[runtime,ingest,embed]'

# THE NAMES THE CODE READS, DERIVED AS THE IMAGE IS BUILT. Deriving them parses the whole package,
# and a container starts from the image's files, so an answer kept in one goes with it. Twice: the
# package is copied here, which `python -m` imports, and installed, which the command imports.
RUN python -c "from beeverforge import environ; environ.names_read()" \
    && cd / && python -c "from beeverforge import environ; environ.names_read()"

# WHICH CODE IS ACTUALLY RUNNING IN THIS IMAGE — the question nobody could answer (2026-08-14).
# The package is BAKED here, not mounted, so `git pull && docker compose up -d` restarts the OLD
# build in silence: the operator ran the diagnostic three times against fixes that were on their
# disk and not in their worker, and neither of us could tell from the output. The stamp is
# computed AFTER the COPY above, so Docker's layer cache refreshes it exactly when the code
# changes and keeps it when nothing did — which is the honest answer either way.
RUN python -c "\
import hashlib, json, pathlib, datetime;\
h = hashlib.sha256();\
[h.update(p.read_bytes()) for p in sorted(pathlib.Path('beeverforge').rglob('*.py'))];\
pathlib.Path('/etc/beeverforge').mkdir(parents=True, exist_ok=True);\
pathlib.Path('/etc/beeverforge/build.json').write_text(json.dumps({\
'code': h.hexdigest()[:12],\
'built_at': datetime.datetime.now(datetime.UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}))"

# The project registry, in two halves (C-12).
#
# The image carries a SEED: immutable, and what this build was shipped knowing. The worker reads a
# WRITABLE path that outlives the image, and copies the seed in on first boot when — and only when
# — it holds no projects yet.
#
# Baking the registry at the path the worker READ meant onboarding a repository cost a rebuild and
# a redeploy, which is disqualifying for a downloadable product; it also meant a rebuild without
# the gitignored deploy/registry.yaml shipped a project-less worker. The seed keeps first boot
# deterministic without the rebuild.
#
# Mount /var/lib/beeverforge to make projects added at runtime survive the next deploy. Without a mount
# the worker still runs — it is simply re-seeded each time, which is exactly today's behaviour.
# TWO COPIES, AND THE ORDER IS THE POINT. `deploy/registry.yaml` is gitignored — it is one
# deployment's real project list — so a COPY of it is a build that only its author can run:
# anybody cloning this repository has no such file, and `docker build` aborts on a missing COPY
# source. The distribution could not be built by the people it is FOR, which is a strange thing
# for a distribution to be.
#
# The DISTRIBUTION seed lands first, and it is EMPTY — `projects: {}` — never the annotated
# example: seeding the documentation's `myapp` entry meant every fresh install booted with a
# phantom project already registered and HELD, which is the first thing the pilot operator saw
# and questioned (2026-08-10). `registry.yam[l]` is a glob that matches the real file when it
# exists and matches NOTHING — without erroring — when it does not, so a deployment build still
# overwrites the seed with its own. One line each, no entrypoint logic.
COPY deploy/registry.seed.yaml /etc/beeverforge/registry.seed.yaml
COPY deploy/registry.yam[l] /etc/beeverforge/registry.seed.yaml
ENV BEEVERFORGE_REGISTRY=/var/lib/beeverforge/registry.yaml
ENV BEEVERFORGE_REGISTRY_SEED=/etc/beeverforge/registry.seed.yaml
VOLUME ["/var/lib/beeverforge"]

# AN INIT IN THE IMAGE, NOT ONLY IN THE COMPOSE FILE (#532). PID 1 inherits every orphan in the
# container, and Python waits only for the children it started: git's detached auto-maintenance
# after each commit or fetch stayed a zombie for the container's life, and a panel ran out of
# processes after 39 hours. `docker-compose.yml` says `init: true`; this holds the property on a
# runtime that starts the image with no init — a cluster's default. `-s` makes tini a subreaper,
# so it reaps whatever it inherits whether it runs as PID 1 or under the daemon's own init.
# The panel's `command:` runs through it too: compose passes it as the arguments.
ENTRYPOINT ["tini", "-s", "--"]
CMD ["python", "-m", "beeverforge.runtime.temporal.worker"]
