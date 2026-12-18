#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
umask 077
if [ ! -x .venv/bin/python ]; then
    if command -v python3.12 >/dev/null 2>&1; then
        python3.12 -m venv .venv
    else
        python3 -c 'import sys;sys.exit(0 if sys.version_info[:2]==(3,12) else "Install Python 3.12 with the venv module.")'
        python3 -m venv .venv
    fi
fi
# Reuse a verified environment on restart. Refresh after a lockfile change.
stamp=.venv/requirements.sha256
fingerprint=$(.venv/bin/python -c 'import sys,hashlib; print(sys.version.split()[0],hashlib.sha256(open("requirements.lock","rb").read()).hexdigest())')
dependencies_match() {
    .venv/bin/python -I - <<'PYTHON'
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
try:
    for line in Path("requirements.lock").read_text().splitlines():
        if line and not line.startswith("#"):
            name, pin = line.split("==")
            if version(name) != pin:
                sys.exit(1)
except PackageNotFoundError:
    sys.exit(1)
PYTHON
}
if [ ! -f "$stamp" ] || [ "$(cat "$stamp")" != "$fingerprint" ] || ! dependencies_match; then
    .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.lock
    .venv/bin/python -m pip check
    printf '%s\n' "$fingerprint" > "$stamp"
fi
exec .venv/bin/python manage.py demo "$@"
