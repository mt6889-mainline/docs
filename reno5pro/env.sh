# SPDX-License-Identifier: GPL-2.0-only
RENO_TOOLS=$(CDPATH= cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT=$(cd -P -- "$RENO_TOOLS/../.." && pwd -P)
export ROOT RENO_TOOLS TMPDIR="$ROOT/.work/tmp" XDG_CACHE_HOME="$ROOT/.work/cache"
export TMP="$TMPDIR" TEMP="$TMPDIR" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME" "$ROOT/out"
export LOCALVERSION=""
export ARCH=arm64 LLVM="$ROOT/clang/bin/" CROSS_COMPILE=aarch64-linux-gnu-
export KBUILD_BUILD_USER=reno KBUILD_BUILD_HOST=mainline
if [[ ${RENO_DISPLAY:-lk} == phonewave ]]; then
    export RENO_BUILD="$ROOT/.work/denial/kernel-build" RENO_DTB=mt6885-oppo-reno5pro-radios
    if [[ ${RENO_VIDEO:-0} == 1 ]]; then
        export RENO_DTB=mt6885-oppo-reno5pro-multimedia
    fi
    if [[ ${RENO_OTG:-0} == 1 ]]; then
        [[ ${RENO_VIDEO:-0} != 1 ]] || { echo 'Choose either OTG or multimedia' >&2; return 1; }
        export RENO_DTB=mt6885-oppo-reno5pro-otg
    fi
    if [[ ${RENO_PERIPHERALS:-0} == 1 ]]; then
        [[ ${RENO_OTG:-0} == 1 ]] || { echo 'The peripherals profile requires OTG' >&2; return 1; }
        export RENO_DTB=mt6885-oppo-reno5pro-peripherals
    fi
elif [[ ${RENO_DISPLAY:-lk} == v2 ]]; then
    export RENO_BUILD="$ROOT/.work/vendor" RENO_DTB=mt6885-oppo-reno5pro-v2
elif [[ ${RENO_DISPLAY:-lk} == video ]]; then
    export RENO_BUILD="$ROOT/.work/video" RENO_DTB=mt6885-oppo-reno5pro-video
elif [[ ${RENO_DISPLAY:-lk} == radios ]]; then
    export RENO_BUILD="$ROOT/.work/radio" RENO_DTB=mt6885-oppo-reno5pro-radios
else
    export RENO_BUILD="$ROOT/.work/kernel" RENO_DTB=mt6885-oppo-reno5pro
fi
kernel_make() (
    if [[ ${RENO_DISPLAY:-lk} == phonewave ]]; then
        # Use a compiler with matching rust-src for the in-tree Binder driver.
        # Leave the toolchain used to cross-build Phonewave services alone.
        if compiler=$(rustup which --toolchain "${RENO_RUST_TOOLCHAIN:-1.99.1}" rustc 2>/dev/null); then
            export PATH="${compiler%/*}:$PATH"
        fi
        export LIBCLANG_PATH="${LIBCLANG_PATH:-$ROOT/clang/lib}"
    fi
    make -C "$ROOT/linux-7.4" O="$RENO_BUILD" -j"${JOBS:-8}" "$@"
)
