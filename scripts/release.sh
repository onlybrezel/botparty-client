#!/bin/sh
# Build the files of one release into dist/. Usage: scripts/release.sh
set -eu
v=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)
rm -rf dist build
python3 -m build -q --wheel
cp requirements.txt streamer/botparty-streamer-* dist/
sums=$(cd dist && sha256sum -- *)
V=$v S=$sums python3 -c 'import os,sys; print(sys.stdin.read().replace("@VERSION@",os.environ["V"]).replace("@SUMS@",os.environ["S"]),end="")' <scripts/install.sh >dist/install.sh
echo "dist/ ready: gh release create v$v dist/* --generate-notes"
