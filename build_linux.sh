#!/usr/bin/env bash
# Nuitka-Onefile-Build (Linux) mit Icon. Erzeugt dist/paperfinder
# Doppelklick/Start ohne Argumente = Autostart-Poll + Web-UI im Browser.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q nuitka ordered-set zstandard patchelf pillow
fi
export PATH="$PWD/.venv/bin:$PATH"  # patchelf fuer Nuitka-Onefile
.venv/bin/python assets/make_icon.py
.venv/bin/python -m nuitka \
  --onefile \
  --output-dir=dist \
  --output-filename=paperfinder \
  --linux-icon=assets/icon.png \
  --company-name="paperFinder" \
  --product-name="paperFinder" \
  --file-version=1.1.0 \
  paperfinder_app.py
echo "Fertig: dist/paperfinder"
./dist/paperfinder --help >/dev/null && echo "Smoke: --help OK"
