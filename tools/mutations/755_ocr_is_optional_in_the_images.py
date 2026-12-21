"""#755: OCR is an optional build argument of the worker image, on by default, held by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/755_ocr_is_optional_in_the_images.py

The guard executes the real OCR `RUN` block with a recording `apt-get` stub and reads the compose
file, the release workflow and the example environment. The claims, each a row:

  1. a build that sets nothing keeps OCR on (row 1);
  2. the OCR packages stay out of every unconditional instruction (row 2);
  3. OCR=false installs nothing (row 3);
  4. OCR=true installs all four packages (row 4);
  5. an unknown value fails the build instead of choosing a variant (row 5);
  6. only the worker image installs an OCR package (row 6);
  7. the worker and core services, the example environment and the release's published worker
     image each keep OCR on, with default true (rows 7-11).
"""

TEST = "tests/test_ocr_is_optional_in_the_images.py"

WORKER = "docker/worker.Dockerfile"
SANDBOX = "docker/sandbox.Dockerfile"
COMPOSE = "docker-compose.yml"
EXAMPLE = ".env.compose.example"
RELEASE = ".github/workflows/release.yml"

_WORKER_OCR_ARG = "ARG OCR=true"
_APT_LINE = ("RUN apt-get update && apt-get install -y --no-install-recommends "
             "git curl ca-certificates tini \\\n")
_SANDBOX_APT_LINE = "--no-install-recommends gh tini procps \\\n"
_WORKER_FALSE = """      false) \\
        echo "OCR not installed: a scanned PDF reports OCR unavailable" ;; \\
"""
_WORKER_TAIL = """      *) \\
        echo "OCR=$OCR is not true or false" >&2; \\
        exit 1 ;; \\
    esac"""
_WORKER_TAIL_NO_EXIT = """      *) \\
        echo "OCR=$OCR is not true or false" >&2 ;;
    esac"""
_WORKER_RELEASE_ROW = (
    "          - image: beeverforge-worker\n"
    "            dockerfile: docker/worker.Dockerfile\n"
    '            build_args: ""\n'
)

_WORKER_COMPOSE_BLOCK = """        DEBIAN_MIRROR: "${DEBIAN_MIRROR:-}"
        # OCR is a build argument of the worker image (`docker/worker.Dockerfile`): true by
        # default so an installation that sets nothing reads scanned PDFs as before; `OCR=false`
        # in `.env.compose` leaves tesseract and poppler-utils out of a build from this checkout.
        OCR: "${OCR:-true}"
"""
_WORKER_COMPOSE_BLOCK_OFF = _WORKER_COMPOSE_BLOCK.replace(
    'OCR: "${OCR:-true}"', 'OCR: "${OCR:-false}"')
_CORE_COMPOSE_BLOCK = """        DEBIAN_MIRROR: "${DEBIAN_MIRROR:-}"
        OCR: "${OCR:-true}"
"""

MUTATIONS = [
    ("a build that sets nothing leaves OCR out", WORKER,
     _WORKER_OCR_ARG, "ARG OCR=false"),
    ("an OCR package comes back into the unconditional apt install", WORKER,
     _APT_LINE, _APT_LINE.replace(" tini \\\n", " tini tesseract-ocr \\\n")),
    ("OCR=false still installs OCR packages", WORKER,
     _WORKER_FALSE,
     """      false) \\
        apt-get update \\
        && apt-get install -y --no-install-recommends tesseract-ocr poppler-utils ;; \\
"""),
    ("OCR=true drops poppler-utils", WORKER,
     "             tesseract-ocr tesseract-ocr-por tesseract-ocr-eng poppler-utils \\\n",
     "             tesseract-ocr tesseract-ocr-por tesseract-ocr-eng \\\n"),
    ("an unknown OCR value is accepted silently", WORKER,
     _WORKER_TAIL, _WORKER_TAIL_NO_EXIT),
    ("another image starts installing an OCR package", SANDBOX,
     _SANDBOX_APT_LINE, _SANDBOX_APT_LINE.replace(" procps \\\n", " procps tesseract-ocr \\\n")),
    ("the worker service stops forwarding OCR", COMPOSE,
     _WORKER_COMPOSE_BLOCK, _WORKER_COMPOSE_BLOCK.replace(
         '        OCR: "${OCR:-true}"\n', '')),
    ("the worker's OCR default flips to false", COMPOSE,
     _WORKER_COMPOSE_BLOCK, _WORKER_COMPOSE_BLOCK_OFF),
    ("the core service stops forwarding OCR", COMPOSE,
     _CORE_COMPOSE_BLOCK, '        DEBIAN_MIRROR: "${DEBIAN_MIRROR:-}"\n'),
    ("the example environment drops its OCR row", EXAMPLE,
     "\nOCR=true\n", "\n"),
    ("the example environment defaults OCR off", EXAMPLE,
     "\nOCR=true\n", "\nOCR=false\n"),
    ("the release builds the published worker image without OCR", RELEASE,
     _WORKER_RELEASE_ROW, _WORKER_RELEASE_ROW.replace(
         'build_args: ""', 'build_args: "OCR=false"')),
]
