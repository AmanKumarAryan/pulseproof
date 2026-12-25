#!/usr/bin/env bash
# Zip extension/ into frontend/public so the website serves it as a download.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -f frontend/public/pulseproof-extension.zip
python3 -c "import shutil; shutil.make_archive('frontend/public/pulseproof-extension', 'zip', 'extension')"
python3 -c "import zipfile; print(len(zipfile.ZipFile('frontend/public/pulseproof-extension.zip').namelist()), 'files in zip')"
