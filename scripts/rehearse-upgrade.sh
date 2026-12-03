#!/bin/sh
# Rehearse an installation's upgrade before a release is tagged (docs/RELEASING.md, rule 2; #879).
#
#   sh scripts/rehearse-upgrade.sh --from v0.2.0 --to v0.3.0
#   sh scripts/rehearse-upgrade.sh --from v0.2.0 --to v0.3.0 --cli-image <image> --report <file>
#
# Run it from a checkout of THE COMMIT TO BE TAGGED: the new version's CLI is built from this
# tree, and its installer and `docker-compose.yml` are read from it. It starts no stack and
# touches no installation: everything happens in a scratch directory it removes.
#
#   --from <tag>        the release an installation would upgrade from, already published
#   --to <tag>          the version about to be tagged, with its `v`; nothing publishes it yet
#   --cli-image <image> the new version's CLI when it is not built here: `:main`'s image by its
#                       digest, when its revision label is this commit
#   --report <file>     also write the result there, as the release's tracking issue carries it
#
# WHAT IT DOES, which is the six steps RELEASING.md lists:
#   1. the previous release's own installer and CLI write a fresh `.env.compose`;
#   2. `scripts/rehearse_upgrade.py mark` gives it a value in every credential, moves every
#      published port and adds a row by hand;
#   3. this tree's installer runs `init --force` in the new CLI, and its pin step;
#   4. `docker compose config` reads what this tree's `docker-compose.yml` would publish;
#   5. `scripts/rehearse_upgrade.py compare` says what was lost, and fails if anything was;
#   6. the scratch directory and the images it made are removed.
#
# THE INSTALLER'S OWN FUNCTIONS RUN `init`, NOT A COPY OF THEM. RELEASING.md says "the way
# `install.sh` runs it", and a second `docker run` line written here would drift from `_cli` the
# first time somebody adds a variable to it — the rehearsal would then pass on an upgrade no
# installer performs. `install.sh` is its functions followed by one last line, `main "$@"`; read
# without that line it defines everything and runs nothing. A test holds that last line in place.
#
# WHAT IS LEFT OUT OF AN INSTALLER'S RUN, and why:
#   - the worker and box images are not pulled: several gigabytes, and `init` runs in the CLI;
#   - `carry_a_0_7_stack` is not run: it stops an OpenFactory 0.7 stack it finds on this machine,
#     and a rehearsal never touches a live installation;
#   - `init` is asked nothing: it gets the answers of an unattended install and no terminal.
set -eu

HERE=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH='' cd -- "$HERE/.." && pwd)

rehearsal_registry="ghcr.io/beeverforge"
rehearsal_releases="https://github.com/BeeverForge/beeverforge-oss/releases"
# The answers `scripts/e2e-in-container.sh` gives the installer, so `init` asks nothing.
rehearsal_answers="--forge github --tracker github --github-auth token --harness claude_code --claude-auth subscription --channel panel --panel-local"

rehearsal_from=""
rehearsal_to=""
rehearsal_cli=""
rehearsal_report=""
rehearsal_scratch=""
rehearsal_built=0
rehearsal_tagged=0

say() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
stop() { printf 'rehearse-upgrade: %s\n' "$*" >&2; exit 1; }

# WHAT THE NETWORK DROPS IS TRIED AGAIN, AND NOTHING ELSE (#894). ghcr.io answered `EOF` half way
# through the previous CLI on 2026-12-02, and the release stopped with its version pull request
# merged. A download runs up to four times, 15, 30 and 60 seconds apart, and says each failed try.
# A check is never tried again: a sum, a function, the upgrade's init, a value, a port.
rehearsal_tries=4
rehearsal_again() {
    rehearsal_tried=1
    rehearsal_wait=15
    until "$@"; do
        [ "$rehearsal_tried" -lt "$rehearsal_tries" ] || return 1
        # on stderr: what is tried again may have its own output sent away
        say "\`$1 $2\` failed (try $rehearsal_tried of $rehearsal_tries), trying again in ${rehearsal_wait}s" >&2
        sleep "$rehearsal_wait"
        rehearsal_tried=$((rehearsal_tried + 1))
        rehearsal_wait=$((rehearsal_wait * 2))
    done
}

while [ $# -gt 0 ]; do
    case "$1" in
        --from) [ $# -ge 2 ] || stop "--from needs a release tag, such as v0.2.0"; rehearsal_from="$2"; shift 2 ;;
        --to) [ $# -ge 2 ] || stop "--to needs the version to be tagged, such as v0.3.0"; rehearsal_to="$2"; shift 2 ;;
        --cli-image) [ $# -ge 2 ] || stop "--cli-image needs an image"; rehearsal_cli="$2"; shift 2 ;;
        --report) [ $# -ge 2 ] || stop "--report needs a file"; rehearsal_report="$2"; shift 2 ;;
        -h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
        *) stop "unknown option \`$1\`; --help lists the options" ;;
    esac
done

case "$rehearsal_from" in v[0-9]*) ;; *) stop "--from takes a release tag with its v, such as v0.2.0, and was given \`$rehearsal_from\`" ;; esac
case "$rehearsal_to" in v[0-9]*) ;; *) stop "--to takes the version to be tagged with its v, such as v0.3.0, and was given \`$rehearsal_to\`" ;; esac
[ "$rehearsal_from" != "$rehearsal_to" ] \
    || stop "--from and --to are both $rehearsal_to: an upgrade is rehearsed from the release before it"

rehearsal_new_cli="${rehearsal_registry}/beeverforge-cli:${rehearsal_to}"

# shellcheck disable=SC2329  # run by the trap below
cleanup() {
    if [ "$rehearsal_tagged" -eq 1 ]; then docker rmi "$rehearsal_new_cli" >/dev/null 2>&1 || true; fi
    if [ "$rehearsal_built" -eq 1 ]; then docker rmi "$rehearsal_cli" >/dev/null 2>&1 || true; fi
    if [ -n "$rehearsal_scratch" ]; then rm -rf "$rehearsal_scratch"; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# A VERSION SOMETHING ALREADY PUBLISHED IS NOT REHEARSED UNDER ITS OWN NAME. The new CLI is given
# the tag the installer will ask for, locally and never pushed; an image already here under that
# tag is a release's, and the rehearsal would run it instead of this tree and then remove it.
if docker image inspect "$rehearsal_new_cli" >/dev/null 2>&1; then
    stop "an image \`$rehearsal_new_cli\` is already on this machine, so $rehearsal_to looks published: the rehearsal is for a version nothing has published. Remove the image if it is a leftover."
fi

rehearsal_scratch=$(mktemp -d "${TMPDIR:-/tmp}/beeverforge-rehearsal.XXXXXX")
rehearsal_dir="$rehearsal_scratch/installation"
mkdir -p "$rehearsal_dir" "$rehearsal_scratch/work" "$rehearsal_scratch/previous"

# `init`, the way an installer runs it. $1: an install.sh; $2: the version it installs;
# $3: 1 for an upgrade (`--force`).
init_as_the_installer_does() {
    rehearsal_installer=$1
    rehearsal_version=$2
    rehearsal_force=$3
    [ "$(tail -n 1 "$rehearsal_installer")" = 'main "$@"' ] \
        || stop "$rehearsal_installer does not end with the line \`main \"\$@\"\`, so its functions cannot be read without running it"
    # THE FUNCTIONS ARE CALLED BY NAME, in an installer that was published as it is: one renamed
    # since that release is said here, before half of an installer's run is done.
    for rehearsal_function in resolve_the_docker_socket resolve_the_work_directory \
        resolve_the_socket_group_a_container_sees run_init _cli; do
        grep -Eq "^${rehearsal_function}\(\) *\{" "$rehearsal_installer" \
            || stop "the installer of $rehearsal_version has no function \`$rehearsal_function\`, which the rehearsal calls: rehearse from a release that has it, or teach scripts/rehearse-upgrade.sh the name that release uses"
    done
    # THE NAMES BELOW ARE THE INSTALLER'S, not this script's: its functions read them, and a
    # linter cannot see into the `eval`.
    # shellcheck disable=SC2034,SC2329
    (
        eval "$(sed '$d' "$rehearsal_installer")"
        in_the_cli_asking_questions() { _cli no-tty "$@"; }
        DIR="$rehearsal_dir"
        VERSION="$rehearsal_version"
        FORCE="$rehearsal_force"
        DRY_RUN=0
        INIT_ARGS="$rehearsal_answers"
        resolve_the_docker_socket
        resolve_the_work_directory
        mkdir -p "$WORK_DIR"
        resolve_the_socket_group_a_container_sees
        run_init
    )
}

step "The previous release, $rehearsal_from: its installer and its CLI write a fresh .env.compose"
for asset in install.sh SHA256SUMS; do
    rehearsal_again curl -fsSL -o "$rehearsal_scratch/previous/$asset" "$rehearsal_releases/download/$rehearsal_from/$asset" \
        || stop "could not download $asset of $rehearsal_from from its release page, in $rehearsal_tries tries"
done
( cd "$rehearsal_scratch/previous" && sha256sum -c SHA256SUMS --ignore-missing >/dev/null 2>&1 ) \
    || ( cd "$rehearsal_scratch/previous" && shasum -a 256 -c SHA256SUMS --ignore-missing >/dev/null 2>&1 ) \
    || stop "the installer of $rehearsal_from does not match its release's SHA256SUMS"
rehearsal_again docker pull --quiet "${rehearsal_registry}/beeverforge-cli:${rehearsal_from}" >/dev/null \
    || stop "could not pull the CLI of $rehearsal_from in $rehearsal_tries tries"
BEEVERFORGE_WORK_DIR="$rehearsal_scratch/work" \
    init_as_the_installer_does "$rehearsal_scratch/previous/install.sh" "$rehearsal_from" 0
[ -f "$rehearsal_dir/.env.compose" ] || stop "the CLI of $rehearsal_from wrote no .env.compose"

step "What a real installation holds: credentials, moved ports, a row added by hand"
python3 "$HERE/rehearse_upgrade.py" mark "$rehearsal_dir/.env.compose"
cp "$rehearsal_dir/.env.compose" "$rehearsal_scratch/before.env"

step "The new version, $rehearsal_to: its CLI from this tree"
if [ -z "$rehearsal_cli" ]; then
    rehearsal_cli="beeverforge-cli:rehearsal-$$"
    rehearsal_again docker build --quiet -f "$ROOT/docker/cli.Dockerfile" -t "$rehearsal_cli" "$ROOT" >/dev/null \
        || stop "could not build the CLI from $ROOT/docker/cli.Dockerfile in $rehearsal_tries tries"
    rehearsal_built=1
    say "built from $ROOT"
else
    docker image inspect "$rehearsal_cli" >/dev/null 2>&1 \
        || rehearsal_again docker pull --quiet "$rehearsal_cli" >/dev/null \
        || stop "the image \`$rehearsal_cli\` is not on this machine and could not be pulled in $rehearsal_tries tries"
    say "given: $rehearsal_cli"
fi
say "image: $(docker image inspect --format '{{.Id}}' "$rehearsal_cli")"
docker tag "$rehearsal_cli" "$rehearsal_new_cli"
rehearsal_tagged=1

step "The upgrade: this tree's installer runs init --force and its pin step"
# NO `BEEVERFORGE_WORK_DIR` HERE, on purpose: an upgrade keeps the work directory its file names
# (#366), and that is the path being rehearsed.
( unset BEEVERFORGE_WORK_DIR; init_as_the_installer_does "$ROOT/install.sh" "$rehearsal_to" 1 )

step "What this tree's docker-compose.yml publishes with that file"
cp "$ROOT/docker-compose.yml" "$rehearsal_dir/docker-compose.yml"
( cd "$rehearsal_dir" && docker compose --env-file .env.compose config --format json ) \
    > "$rehearsal_scratch/config.json" \
    || stop "docker compose could not read the upgraded installation's configuration"

step "Before and after"
rehearsal_result=0
python3 "$HERE/rehearse_upgrade.py" compare "$rehearsal_scratch/before.env" "$rehearsal_dir/.env.compose" \
    --to "$rehearsal_to" --config "$rehearsal_scratch/config.json" > "$rehearsal_scratch/report.md" \
    || rehearsal_result=$?
cat "$rehearsal_scratch/report.md"
if [ -n "$rehearsal_report" ]; then cp "$rehearsal_scratch/report.md" "$rehearsal_report"; fi
exit "$rehearsal_result"
