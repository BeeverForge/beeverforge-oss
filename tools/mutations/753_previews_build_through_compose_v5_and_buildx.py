"""#753: the worker carries Docker Compose v5 and buildx, each pinned and checked against its
release's SHA-256 on both platforms, its build refuses other versions, and the preview row names a
missing buildx, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/753_previews_build_through_compose_v5_and_buildx.py

The guards read the worker Dockerfile's instructions, never its comments, execute its version
check against a stand-in `docker`, and drive the row's prerequisites. The claims:

  1. compose goes back to v2 (row 1);
  2. a plugin is fetched unchecked, from elsewhere, or for one platform only (rows 2-5);
  3. the final stage copies one platform's binary whatever it builds, or no buildx (rows 6-7);
  4. the build's check stops refusing another compose or another buildx, or refuses a missing
     buildx without naming it (rows 8-10);
  5. the row stops asking for buildx, or asks and says nothing (rows 11-12).
"""

TEST = "tests/test_previews_build_through_the_pinned_compose_v5_and_buildx.py"
ROW_TEST = "tests/test_the_compose_row_runs_what_was_admitted.py"

WORKER = "docker/worker.Dockerfile"
ROW = "beeverforge/adapters/preview/compose.py"

MUTATIONS = [
    ("TODAY'S DEFECT: compose is v2 again", WORKER,
     "ARG COMPOSE_VERSION=v5.8.1\n", "ARG COMPOSE_VERSION=v2.32.4\n"),
    ("the amd64 compose is fetched with no checksum", WORKER,
     "ADD --chmod=0755 --checksum=sha256:cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359 \\\n",
     "ADD --chmod=0755 \\\n"),
    ("the amd64 compose checksum is only in a comment", WORKER,
     "ADD --chmod=0755 --checksum=sha256:cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359 \\\n",
     "# --checksum=sha256:cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359\n"
     "ADD --chmod=0755 \\\n"),
    ("the arm64 buildx comes from somewhere else", WORKER,
     "https://github.com/docker/buildx/releases/download/${BUILDX_VERSION}/buildx-${BUILDX_VERSION}.linux-arm64",
     "https://example.com/buildx-${BUILDX_VERSION}.linux-arm64"),
    ("buildx is fetched for amd64 only", WORKER,
     "ADD --chmod=0755 --checksum=sha256:05c88e0f9152825e609a1cdb391faf14d5f94d23d071eaecb87bae69d98da8b8 \\\n"
     "    https://github.com/docker/buildx/releases/download/${BUILDX_VERSION}/buildx-${BUILDX_VERSION}.linux-arm64 \\\n"
     "    /arm64/docker-buildx\n", ""),
    ("the final stage copies amd64's compose whatever it builds", WORKER,
     "COPY --from=compose-plugin /${TARGETARCH}/docker-compose ",
     "COPY --from=compose-plugin /amd64/docker-compose "),
    ("the final stage copies no buildx", WORKER,
     "COPY --from=compose-plugin /${TARGETARCH}/docker-buildx /usr/local/lib/docker/cli-plugins/docker-buildx\n",
     ""),
    ("the build accepts any compose", WORKER,
     '    if [ "$compose" != "$COMPOSE_VERSION" ]; then \\\n',
     '    if false; then \\\n'),
    ("the build accepts any buildx", WORKER,
     "      *) echo \"docker buildx answers '$buildx', not the pinned $BUILDX_VERSION\" >&2; exit 1 ;; \\\n",
     "      *) ;; \\\n"),
    ("a missing buildx fails the build without saying so", WORKER,
     '      echo "docker buildx is not usable: $buildx" >&2; exit 1; }; \\\n',
     '      exit 1; }; \\\n'),
    ("the row never asks for buildx", ROW,
     '        buildx = _host(["docker", "buildx", "version"], env=env, timeout=30)\n        if buildx.rc:\n',
     '        buildx = _host(["docker", "buildx", "version"], env=env, timeout=30)\n        if False:\n',
     ROW_TEST),
    ("the row asks for buildx and names compose instead", ROW,
     '            out.append(f"the buildx plugin is not usable with DOCKER_CONFIG',
     '            out.append(f"the compose plugin is not usable with DOCKER_CONFIG',
     ROW_TEST),
]
