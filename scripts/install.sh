#!/bin/sh
# Installs or updates the BotParty robot client:
#   curl -fsSL https://github.com/onlybrezel/botparty-client/releases/latest/download/install.sh | sudo sh
# Goes back to the version before the last update:
#   curl -fsSL https://github.com/onlybrezel/botparty-client/releases/latest/download/install.sh | sudo sh -s -- --back
set -eu

VERSION=@VERSION@
SUMS='@SUMS@'
URL=${BOTPARTY_URL:-https://github.com/onlybrezel/botparty-client/releases/download/v$VERSION}
ROOT=/opt/botparty # one folder for each version, "current" and "previous" point to two of them
CONFIG=/etc/botparty/config.yaml
UNIT=/etc/systemd/system/botparty-robot.service

die() {
  echo >&2
  echo "$*" >&2
  exit 1
}

# Point a link at a version in one step.
point() { ln -sfn "$2" "$ROOT/$1.new" && mv -T "$ROOT/$1.new" "$ROOT/$1"; }

use() {
  point current "$1"
  ln -sfn "$ROOT/current/bin/botparty-robot" /usr/local/bin/botparty-robot
  install -m 644 "$ROOT/$1/share/botparty/botparty-robot.service" "$UNIT"
  systemctl daemon-reload
}

# Start the robot and watch it for a while. A crash right after the start counts as a failure.
starts() {
  systemctl reset-failed botparty-robot 2>/dev/null || true
  systemctl restart botparty-robot 2>/dev/null || return 1
  seconds=0
  while [ "$seconds" -lt 15 ]; do
    sleep 1
    seconds=$((seconds + 1))
    systemctl is-active -q botparty-robot || return 1
  done
  [ "$(systemctl show -p NRestarts --value botparty-robot)" = 0 ]
}

works() { [ -e "$1/.complete" ] && "$1/bin/python" -c 'import botparty_robot.client' 2>/dev/null; }

go_back() {
  now=$(readlink "$ROOT/current") && old=$(readlink "$ROOT/previous") && [ -d "$ROOT/$old" ] ||
    die "There is no earlier version to go back to."
  use "$old"
  point previous "$now"
  starts || die "Version $old does not start. Find out why: sudo botparty-robot check"
  echo "The robot runs version $old again. The install command brings you back to the newest one."
}

check_system() {
  if ! command -v apt-get >/dev/null || ! command -v systemctl >/dev/null; then
    die "This system is not supported. Use Raspberry Pi OS (64-bit), Debian or Ubuntu."
  fi
  case $(dpkg --print-architecture) in
    arm64 | amd64) ;;
    *) die "BotParty needs a 64-bit system, and this one is 32-bit.
Write the SD card again with Raspberry Pi Imager and choose Raspberry Pi OS (64-bit)." ;;
  esac
  mkdir -p "$ROOT"
  [ "$(df -Pm "$ROOT" | awk 'NR == 2 { print $4 }')" -ge 1500 ] ||
    die "Not enough space: BotParty needs 1.5 GB. Delete something or use a larger SD card."
}

install_packages() {
  echo "Installing system packages ..."
  packages="python3-venv ffmpeg alsa-utils espeak-ng ca-certificates curl"
  apt-get update -q </dev/null >/dev/null || die "apt-get update failed. Is the robot connected to the internet?"
  # Only Raspberry Pi OS has these two: the GPIO pins and the Pi camera.
  apt-cache show python3-rpi-lgpio >/dev/null 2>&1 && packages="$packages python3-rpi-lgpio"
  if ! command -v rpicam-vid >/dev/null && apt-cache show rpicam-apps-lite >/dev/null 2>&1; then
    packages="$packages rpicam-apps-lite"
  fi
  # shellcheck disable=SC2086
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends $packages \
    </dev/null >"$work/apt.log" 2>&1 || {
    tail -n 15 "$work/apt.log" >&2
    die "The system packages could not be installed. Try: sudo apt --fix-broken install"
  }
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' ||
    die "This system is too old. BotParty needs Raspberry Pi OS Bookworm (Debian 12) or newer."
}

create_user() {
  id botparty >/dev/null 2>&1 ||
    useradd --system --user-group --home-dir /var/lib/botparty --shell /usr/sbin/nologin botparty
  for group in video audio render dialout gpio i2c spi plugdev; do
    if getent group "$group" >/dev/null; then usermod -aG "$group" botparty; fi
  done
  install -d -m 750 -g botparty "${CONFIG%/*}"
}

install_version() {
  echo "Downloading BotParty $VERSION ..."
  wheel=botparty_robot-$VERSION-py3-none-any.whl
  for file in "$wheel" requirements.txt; do
    curl -fsSL --retry 3 -o "$work/$file" "$URL/$file" </dev/null ||
      die "Download failed. Nothing was changed. Try again in a few minutes."
  done
  (cd "$work" && echo "$SUMS" | sha256sum -c --strict --quiet) >/dev/null 2>&1 ||
    die "The download is damaged. Nothing was changed. Try again in a few minutes."
  rm -rf "$dir"
  python3 -m venv --system-site-packages "$dir"
  # --ignore-installed: never rely on a system package that a later apt upgrade could change.
  pip="$dir/bin/pip --disable-pip-version-check --no-cache-dir -q install --ignore-installed"
  # pip also complains about system packages that have nothing to do with BotParty.
  { $pip --only-binary :all: --require-hashes -r "$work/requirements.txt" &&
    $pip --no-index --no-deps "$work/$wheel"; } </dev/null >"$work/pip.log" 2>&1 || {
    tail -n 15 "$work/pip.log" >&2
    die "The installation failed. The robot was not changed. Try again in a few minutes."
  }
  touch "$dir/.complete"
  if ! works "$dir"; then
    "$dir/bin/python" -c 'import botparty_robot.client' 2>&1 | tail -n 1 >&2
    rm -rf "$dir"
    die "Version $VERSION does not run on this system. The robot was not changed."
  fi
}

# Version 0.2 kept its files directly in /opt/botparty.
remove_old_layout() {
  rm -rf "$ROOT"/venv "$ROOT"/source "$ROOT"/libexec "$ROOT"/ota "$ROOT"/.install-staging.* \
    "$ROOT"/botparty-service-launcher* "$ROOT"/installed-wheel* \
    "$ROOT"/venv.rollback.* "$ROOT"/libexec.rollback.* "$ROOT"/source.rollback.*
}

remove_other_versions() {
  keep=$(readlink "$ROOT/previous" || true)
  for folder in "$ROOT"/[0-9]*; do
    case ${folder##*/} in "$VERSION" | "$keep") ;; *) rm -rf "$folder" ;; esac
  done
}

main() {
  [ "$(id -u)" = 0 ] || die "Please run this with sudo."
  case ${1:-} in
    '') ;;
    --back)
      go_back
      exit 0
      ;;
    *) die "Unknown option $1. The only option is --back." ;;
  esac

  check_system
  work=$(mktemp -d "$ROOT/.download.XXXXXX")
  export TMPDIR="$work" # /tmp can be too small on a Pi
  trap 'rm -rf "$work"' EXIT
  trap 'exit 130' INT TERM
  install_packages
  create_user

  dir=$ROOT/$VERSION
  works "$dir" || install_version

  before=$(readlink "$ROOT/current" || true)
  ran=no
  if systemctl is-active -q botparty-robot; then ran=yes; fi
  if [ -e "$UNIT" ]; then cp "$UNIT" "$work/unit"; fi
  use "$VERSION"

  if [ ! -e "$CONFIG" ]; then
    echo "BotParty $VERSION is installed."
    if (: </dev/tty) 2>/dev/null; then
      echo
      rm -rf "$work"
      exec botparty-robot setup </dev/tty >/dev/tty 2>&1
    fi
    echo "Next step: sudo botparty-robot setup"
    exit 0
  fi

  if [ "$ran" = yes ]; then
    echo "Restarting the robot ..."
    if ! starts; then
      if [ -n "$before" ] && [ "$before" != "$VERSION" ]; then
        use "$before"
      elif [ -z "$before" ] && [ -e "$work/unit" ]; then
        rm -f "$ROOT/current" /usr/local/bin/botparty-robot
        install -m 644 "$work/unit" "$UNIT"
        systemctl daemon-reload
      else
        die "The robot does not start. Find out why: sudo botparty-robot check"
      fi
      journalctl -u botparty-robot -n 5 -o cat --no-pager >&2 || true
      rm -rf "$dir"
      starts || die "Neither version $VERSION nor the old one starts: sudo botparty-robot check"
      die "Version $VERSION does not start on this robot. The old version is running again."
    fi
  elif systemctl is-enabled -q botparty-robot 2>/dev/null && starts; then
    ran=yes
  fi

  if [ -n "$before" ] && [ "$before" != "$VERSION" ]; then point previous "$before"; fi
  remove_old_layout
  remove_other_versions
  if [ "$before" = "$VERSION" ]; then
    echo "BotParty $VERSION is installed. It was already the newest version."
  else
    echo "BotParty is now version $VERSION."
  fi
  [ "$ran" = yes ] || echo "The robot is not running. Find out why: sudo botparty-robot check"
}

# Everything is read before anything runs, so a broken download does no harm.
main "$@"
