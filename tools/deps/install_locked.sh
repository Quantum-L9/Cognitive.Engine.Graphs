#!/usr/bin/env bash
# --- L9_META ---
# l9_schema: 1
# origin: engine-specific
# engine: graph
# layer: [tooling]
# tags: [tooling, ci, dependencies, supply-chain]
# owner: engine-team
# status: active
# --- /L9_META ---
#
# Install a dependency profile from uv.lock, the repository's single lock
# (SonarCloud githubactions:S8541/S8544, OpenSSF Scorecard Pinned-Dependencies).
#
#   bash tools/deps/install_locked.sh ci       # [dependency-groups] ci only + Core tools
#   bash tools/deps/install_locked.sh full     # project + every group (with the Gate SDK) + Core tools
#   bash tools/deps/install_locked.sh runtime  # project + licenses (with the Gate SDK)
#   bash tools/deps/install_locked.sh tools    # [dependency-groups] tools (pyyaml, yamllint)
#   bash tools/deps/install_locked.sh uv       # uv only (for `uv lock --check`)
#
# `uv sync --locked` installs exactly the versions uv.lock records and verifies
# every distribution against the sha256 the lock holds; it fails when uv.lock
# no longer matches pyproject.toml instead of re-resolving. The Gate SDK is a
# git source pinned to the commit uv.lock records (scripts/validate_sdk_pin.py);
# every other package installs from a locked wheel
# (tests/unit/test_uv_lock.py). uv itself is installed first from
# tools/deps/uv-bootstrap.txt with pip --require-hashes.
#
# Core-owned tools (pip, pre-commit, ruff, mypy, pytest) are not in uv.lock
# ([tool.uv] exclude-dependencies). The ci and full profiles install them from
# Quantum-L9/l9-ci-core's installer pins at the v2 tag (L9_CI_CORE_REF), the
# same file install-consumer-ci@v2 installs, so a Core bump reaches this
# repository with no edit here. Every line must be an exact name==version pin.
#
# bandit and pip-audit (the security job's scanners) are Core-owned too, but
# Core's installer pins do not list them yet. Their versions come from Core's
# toolchain-lock.json at Core main (L9_CI_CORE_LOCK_REF), the reference the
# org's required workflow runs; a tool missing from that lock fails the install.
#
# Target environment: UV_PROJECT_ENVIRONMENT when set (Repo.mk: .venv; Docker:
# /opt/venv), otherwise the environment of $PYTHON (default: python on PATH),
# so a CI step's later `python -m pytest` sees what was installed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${PYTHON:-python}"

case "${1:-}" in
  ci) groups=(--only-group ci) ;;
  full) groups=(--all-groups --extra solver) ;;  # CI and dev only; no image installs full
  runtime) groups=(--no-default-groups --group licenses) ;;
  tools) groups=(--only-group tools) ;;
  uv) groups=() ;;
  *) echo "usage: $0 ci|full|runtime|tools|uv" >&2; exit 2 ;;
esac

# An environment uv created (uv venv, or uv sync replacing one) carries no pip;
# a .venv left by an interrupted earlier setup is one. Restore pip from the
# interpreter's own ensurepip so the hash-pinned uv bootstrap below can run.
if ! "$PYTHON" -m pip --version >/dev/null 2>&1; then
  "$PYTHON" -m ensurepip --default-pip >/dev/null
fi
# Keep --require-hashes on this command line. Scorecard's pin probe does not
# follow a bash array, so a split `pip install "${args[@]}"` is an unpinned pipCommand.
"$PYTHON" -m pip install --disable-pip-version-check --quiet --no-deps --require-hashes -r "$ROOT/tools/deps/uv-bootstrap.txt"
[[ "$1" == "uv" ]] && exit 0

if [[ -z "${UV_PROJECT_ENVIRONMENT:-}" ]]; then
  UV_PROJECT_ENVIRONMENT="$("$PYTHON" -c 'import sys; print(sys.prefix)')"
fi
export UV_PROJECT_ENVIRONMENT
export UV_PYTHON_DOWNLOADS=never

# uv sync removes and recreates a project virtual environment whose interpreter
# does not satisfy requires-python, and with it the uv installed into it above,
# so every later "$PYTHON" -m uv fails with "No module named uv" (a host whose
# python3 is not the pinned minor, e.g. 3.13 against ">=3.12,<3.13"). When the
# existing environment does not satisfy the pin, recreate it first with the
# interpreter uv resolves from the project (the one uv sync would choose; with
# --system so the wrong environment itself is not the answer), then put uv back
# into it. An environment that satisfies the pin is left alone, and discovery
# never runs for it. The check uses the specifier code pip vendors ("$PYTHON"
# has pip above); if it cannot run, or the environment's interpreter cannot (a
# rebuild interrupted earlier), the environment counts as not satisfying. pip
# comes back from the new interpreter's own ensurepip, not a download.
if [[ -f "$UV_PROJECT_ENVIRONMENT/pyvenv.cfg" ]]; then
  have="$("$UV_PROJECT_ENVIRONMENT/bin/python" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)" || have=unusable
  satisfies='import sys, tomllib
from pip._vendor.packaging.specifiers import SpecifierSet
with open(sys.argv[1], "rb") as f:
    spec = tomllib.load(f)["project"]["requires-python"]
sys.exit(0 if sys.argv[2] in SpecifierSet(spec) else 1)'
  if ! "$PYTHON" -c "$satisfies" "$ROOT/pyproject.toml" "$have" 2>/dev/null; then
    pinned="$("$PYTHON" -m uv python find --project "$ROOT" --system)"
    echo "install_locked: $UV_PROJECT_ENVIRONMENT runs Python $have, outside the project's requires-python: recreating it with $pinned" >&2
    if [[ -e "$UV_PROJECT_ENVIRONMENT/.git" ]]; then
      echo "install_locked: $UV_PROJECT_ENVIRONMENT is a checkout; refusing to rebuild it in place, recreate it by hand" >&2
      exit 1
    fi
    # --allow-existing replaces the interpreter links in place and deletes nothing; the
    # other files it writes (pyvenv.cfg, .gitignore, CACHEDIR.TAG, activation scripts)
    # are moved aside first under a new unique name, so none is overwritten.
    # Without pyvenv.cfg the environment's own interpreter no longer runs as that
    # environment, so resolve the uv executable before anything moves.
    uv_bin="$("$PYTHON" -c 'import sys, uv; sys.stdout.write(uv.find_uv_bin())')"
    stamp="unusable-$(date +%Y%m%dT%H%M%S)-$$"
    shopt -s nullglob
    for f in "$UV_PROJECT_ENVIRONMENT/pyvenv.cfg" "$UV_PROJECT_ENVIRONMENT/.gitignore" \
      "$UV_PROJECT_ENVIRONMENT/CACHEDIR.TAG" "$UV_PROJECT_ENVIRONMENT"/bin/activate* \
      "$UV_PROJECT_ENVIRONMENT"/bin/{Activate.ps1,deactivate.bat,pydoc.bat}; do
      case "${f##*/}" in *.unusable*) continue ;; *) ;; esac
      if [[ -e "$f" || -L "$f" ]]; then
        mv -n "$f" "$f.$stamp" && [[ ! -e "$f" && ! -L "$f" ]] \
          || { echo "install_locked: cannot move $f aside" >&2; exit 1; }
      fi
    done
    shopt -u nullglob
    "$uv_bin" venv --allow-existing --python "$pinned" "$UV_PROJECT_ENVIRONMENT"
    if ! "$PYTHON" -m uv --version >/dev/null 2>&1; then
      "$PYTHON" -m ensurepip --default-pip >/dev/null
      "$PYTHON" -m pip install --disable-pip-version-check --quiet --no-deps --require-hashes -r "$ROOT/tools/deps/uv-bootstrap.txt"
    fi
  fi
fi

# --inexact keeps what the target already holds (pip, uv itself, a runner's
# own packages); --locked refuses a uv.lock that pyproject.toml has outgrown.
"$PYTHON" -m uv sync --project "$ROOT" --locked --inexact --no-install-project "${groups[@]}"

case "$1" in
  ci|full) ;;
  *) exit 0 ;;
esac

CORE_REF="${L9_CI_CORE_REF:-v2}"
CORE_PINS_URL="https://raw.githubusercontent.com/Quantum-L9/l9-ci-core/${CORE_REF}/.github/actions/install-consumer-ci/requirements-consumer-ci.txt"
CORE_LOCK_REF="${L9_CI_CORE_LOCK_REF:-main}"
CORE_LOCK_URL="https://raw.githubusercontent.com/Quantum-L9/l9-ci-core/${CORE_LOCK_REF}/.github/actions/install-consumer-ci/toolchain-lock.json"
pins="$(mktemp)"
trap 'rm -f "$pins"' EXIT
# Python, not curl: the slim Docker base images carry no curl. A lost connection, a 429
# and a 5xx are tried again after 2, 5 and 10 seconds; any other answer (a 404 above
# all) fails at once. The fourth attempt is the last; there is no fallback version.
"$PYTHON" - "$CORE_PINS_URL" "$pins" "$CORE_LOCK_URL" bandit pip-audit <<'PY'
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.request


def download(source):
    waits = [2, 5, 10]
    while True:
        try:
            with urllib.request.urlopen(source, timeout=60) as response:  # noqa: S310 - fixed https URL
                return response.read().decode("utf-8")
        except (OSError, http.client.HTTPException) as exc:
            answered = isinstance(exc, urllib.error.HTTPError)
            if not waits or (answered and exc.code != 429 and exc.code < 500):
                sys.exit(f"install_locked: cannot download {source}: {exc!r}")
            wait = waits.pop(0)
            sys.stderr.write(f"install_locked: {source}: {exc!r}; trying again in {wait}s\n")
            time.sleep(wait)


url, dest, lock_url, *lock_tools = sys.argv[1:]
text = download(url)
pins = []
for raw in text.splitlines():
    line = raw.strip()
    if not line or line.startswith("#"):
        continue
    if not re.fullmatch(r"[A-Za-z0-9._-]+==[0-9][^\s]*", line):
        sys.exit(f"install_locked: Core pin line is not name==version: {line!r}")
    pins.append(line)
if not pins:
    sys.exit(f"install_locked: no Core pins at {url}")
lock = json.loads(download(lock_url))
pinned = {line.split("==", 1)[0].lower() for line in pins}
for tool in lock_tools:
    if tool in pinned:
        continue
    if tool not in lock:
        sys.exit(f"install_locked: Core's lock at {lock_url} names no {tool}")
    pins.append(f"{tool}=={lock[tool]}")
with open(dest, "w", encoding="utf-8") as stream:
    stream.write("\n".join(pins) + "\n")
print("install_locked: Core tools " + " ".join(pins))
PY

if [[ -x "$UV_PROJECT_ENVIRONMENT/bin/python" ]]; then
  target="$UV_PROJECT_ENVIRONMENT/bin/python"
else
  target="$PYTHON"
fi
# --only-binary :all: as Core's installer does: installing a tool never runs an sdist build.
# --no-config: `uv pip` otherwise reads [tool.uv] from pyproject.toml, whose
# exclude-dependencies drops exactly these tools and reports success.
"$PYTHON" -m uv pip install --no-config --python "$target" --only-binary :all: -r "$pins"
# Fail closed: prove each pin is what the target now imports.
"$target" - "$pins" <<'PY'
import sys
from importlib.metadata import PackageNotFoundError, version

wrong = []
for line in open(sys.argv[1], encoding="utf-8").read().split():
    name, pinned = line.split("==", 1)
    try:
        found = version(name)
    except PackageNotFoundError:
        found = "missing"
    if found != pinned:
        wrong.append(f"{name}: want {pinned}, have {found}")
if wrong:
    sys.exit("install_locked: Core tools not installed: " + "; ".join(wrong))
PY
