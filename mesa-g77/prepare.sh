#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Assemble a cross sysroot without installing anything into the host.
set -euo pipefail
here=$(dirname "$(realpath "$0")")
root=$(realpath "$here/../..")
g=$root/.work/g77
export TMPDIR=$root/.work/tmp TMP=$root/.work/tmp TEMP=$root/.work/tmp
export XDG_CACHE_HOME=$g/cache UV_CACHE_DIR=$g/cache/uv PYTHONDONTWRITEBYTECODE=1
mkdir -p "$TMPDIR" "$g"/{pkgs,host,sysroot}
cd "$g"
if [[ ! -x venv/bin/python ]]; then
    uv venv --python /usr/bin/python3 --system-site-packages venv
fi
uv pip install --python venv/bin/python meson==1.13.1 ninja==1.13.2 Mako==1.4.3 \
    MarkupSafe==3.0.4 ply==3.11 packaging==26.4
while read -r hash url; do
    name=${url##*/}
    archive=pkgs/$name
    for path in "../denial/pkgs/$name" "../arch/pkgs/$name"; do
        if [[ -f $path ]]; then archive=$path; break; fi
    done
    if [[ ! -f $archive ]]; then
        curl -fLsS --retry 2 --max-time 240 -o "$archive.part" "$url"
        echo "$hash  $archive.part" | sha256sum -c -
        mv "$archive.part" "$archive"
    fi
    echo "$hash  $archive" | sha256sum -c -
    case $name in
        qemu-user-static-*) bsdtar xf "$archive" -C host usr/bin/qemu-aarch64-static ;;
        spirv-llvm-translator-*) bsdtar xf "$archive" -C host usr ;;
        wayland-protocols-*) bsdtar xf "$archive" -C sysroot usr/share ;;
        vulkan-tools-*) bsdtar xf "$archive" -C sysroot usr/bin/vulkaninfo ;;
        *) bsdtar xf "$archive" -C sysroot --exclude='usr/lib/getconf' --exclude='usr/share/doc' \
            --exclude='usr/share/man' --exclude='usr/share/locale' --exclude='usr/libexec' \
            --exclude='usr/lib/gcc/*/*/cc1*' --exclude='usr/lib/gcc/*/*/lto*' \
            --exclude='usr/lib/gcc/*/*/plugin*' usr ;;
    esac
done < "$here/packages.sha256"
if [[ ! -e sysroot/lib ]]; then ln -s usr/lib sysroot/lib; fi
sed -i "s|^prefix=.*|prefix=$g/host/usr|" host/usr/lib/pkgconfig/LLVMSPIRVLib.pc
