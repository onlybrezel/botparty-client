#!/bin/sh
# BotParty robot client: install, update, go back.
#   sudo sh install.sh          install this release, or update to it
#   sudo sh install.sh --back   return to the version used before
set -eu
VERSION=@VERSION@
SUMS='@SUMS@'
URL=${BOTPARTY_URL:-https://github.com/onlybrezel/botparty-client/releases/download/v$VERSION}
ROOT=/opt/botparty
CONFIG=/etc/botparty/config.yaml
UNIT=/etc/systemd/system/botparty-robot.service

die() { echo "$*" >&2; exit 1; }
use() { ln -sfn "$1" "$ROOT/current.new" && mv -T "$ROOT/current.new" "$ROOT/current"; }
running() { systemctl restart botparty-robot && sleep 5 && systemctl is-active -q botparty-robot; }

[ "$(id -u)" = 0 ] || die "Please run with sudo."
if [ "${1:-}" = --back ]; then
  old=$(readlink "$ROOT/previous") || die "There is no previous version."
  now=$(readlink "$ROOT/current"); use "$old"; ln -sfn "$now" "$ROOT/previous"
  running || die "Version $old did not start: journalctl -u botparty-robot"
  echo "Now running $old."; exit 0
fi

case "$(uname -m)/$(getconf LONG_BIT)" in
  aarch64/64) arch=arm64 ;; x86_64/64) arch=amd64 ;;
  *) die "A 64-bit system is required (Raspberry Pi OS 64-bit)." ;;
esac
apt-get install -y -q python3-venv ffmpeg curl ca-certificates >/dev/null
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Python 3.11 or newer is required."
id botparty >/dev/null 2>&1 || useradd --system --home-dir /var/lib/botparty --shell /usr/sbin/nologin botparty
for g in video audio render dialout gpio i2c spi plugdev; do
  if getent group $g >/dev/null; then usermod -aG $g botparty; fi
done

dir=$ROOT/$VERSION
wheel=botparty_robot-$VERSION-py3-none-any.whl
if [ ! -e "$dir/.complete" ]; then
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  for f in "$wheel" requirements.txt "botparty-streamer-$arch"; do
    curl -fsSL --retry 3 -o "$tmp/$f" "$URL/$f"
  done
  (cd "$tmp" && echo "$SUMS" | sha256sum -c --strict --quiet --ignore-missing) || die "Checksum mismatch, nothing was changed."
  rm -rf "$dir"
  python3 -m venv --system-site-packages "$dir"
  "$dir/bin/pip" install -q --disable-pip-version-check --only-binary :all: --require-hashes -r "$tmp/requirements.txt"
  "$dir/bin/pip" install -q --disable-pip-version-check --no-index --no-deps "$tmp/$wheel"
  install -d "$dir/streamer"
  install -m 755 "$tmp/botparty-streamer-$arch" "$dir/streamer/botparty-streamer"
  sha256sum "$dir/streamer/botparty-streamer" >"$dir/streamer/botparty-streamer.sha256"
  touch "$dir/.complete"
fi

install -d -m 750 -g botparty /etc/botparty
[ -e "$CONFIG" ] || install -m 640 -g botparty "$dir/share/botparty/config.example.yaml" "$CONFIG"
runuser -u botparty -- "$dir/bin/botparty-robot" --config "$CONFIG" config validate || die "The new version rejects $CONFIG, nothing was changed."
before=$(readlink "$ROOT/current" || true)
use "$VERSION"
ln -sf "$ROOT/current/bin/botparty-robot" /usr/local/bin/botparty-robot
install -m 644 "$dir/share/botparty/botparty-robot.service" "$UNIT"
systemctl daemon-reload
if [ -z "$before" ]; then
  systemctl enable -q botparty-robot
  echo "Installed $VERSION. Add your token to $CONFIG, then: sudo systemctl start botparty-robot"; exit 0
fi
if systemctl is-active -q botparty-robot && ! running; then
  use "$before"; running || true; die "$VERSION did not start, back on $before."
fi
if [ "$before" != "$VERSION" ]; then ln -sfn "$before" "$ROOT/previous"; fi
for d in "$ROOT"/[0-9]*; do
  case "${d##*/}" in "$VERSION" | "$(readlink "$ROOT/previous" || true)") ;; *) rm -rf "$d" ;; esac
done
echo "Updated from $before to $VERSION."
