"""Run with the repository's tools/mutate.py from 3fa4c123^."""

TEST = "tests/test_the_images_use_a_patched_pip.py"
STEP = "RUN python -m pip install --no-cache-dir pip==26.3.1"
MUTATIONS = [
    ("Let the inherited pip install uv", "docker/base-python.Dockerfile", STEP, ""),
    ("Keep the CLI on the previous patch line", "docker/cli.Dockerfile", STEP,
     STEP.replace("26.3.1", "26.2.2")),
    ("Install application dependencies before fixing pip", "docker/worker.Dockerfile", STEP,
     "RUN sh docker/install-addons.sh '.'\n" + STEP),
]
