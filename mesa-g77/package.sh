#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
here=$(dirname "$(realpath "$0")")
export ROOT=$(realpath "$here/../..")
export G=$ROOT/.work/g77 M=$ROOT/mesa-stuff/mesa
export TMPDIR=$ROOT/.work/tmp TMP=$ROOT/.work/tmp TEMP=$ROOT/.work/tmp
export XDG_CACHE_HOME=$G/cache PYTHONDONTWRITEBYTECODE=1
export PATH=$G/venv/bin:$G/host/usr/bin:$PATH
export PKGDEST=$ROOT/out/mesa-g77-combined
mkdir -p "$TMPDIR" "$PKGDEST" "$G/package"
cd "$G/package"
cp "$here"/{PKGBUILD,build.sh} .
cat >makepkg.conf <<'CONF'
source /etc/makepkg.conf
CARCH=aarch64
CHOST=aarch64-unknown-linux-gnu
PKGEXT=.pkg.tar.zst
PACKAGER='CPH2201 local build <build@localhost.invalid>'
CONF
# Dependencies come from the AArch64 sysroot and isolated host tools.
makepkg --config "$PWD/makepkg.conf" --nodeps --cleanbuild --force --noconfirm
