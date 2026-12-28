#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
here=$(dirname "$(realpath "$0")")
export ROOT=$(realpath "$here/../../..")
export TMPDIR=$ROOT/.work/tmp TMP=$ROOT/.work/tmp TEMP=$ROOT/.work/tmp
export XDG_CACHE_HOME=$ROOT/.work/g77/cache PYTHONDONTWRITEBYTECODE=1
export PKGDEST=$ROOT/out/mesa-g77-droidloom
work=$ROOT/.work/g77/droidloom/package
"$here/build.sh"
mkdir -p "$work" "$PKGDEST"
cd "$work"
cp "$here"/{PKGBUILD,revision,project.py,mesa-g77-droidloom.service,mesa-g77.conf} .
cat >makepkg.conf <<'CONF'
source /etc/makepkg.conf
CARCH=aarch64
CHOST=aarch64-unknown-linux-gnu
PKGEXT=.pkg.tar.zst
PACKAGER='CPH2201 local build <build@localhost.invalid>'
CONF
makepkg --config "$PWD/makepkg.conf" --nodeps --cleanbuild --force --noconfirm
