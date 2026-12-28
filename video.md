# Hardware video on the Reno5 Pro

[Port status](README.md) · [Build profiles](build.md) · [Validation history](validation.md#check-jpeg-and-h264-separately)

The phone encoded **732 pictures on diagnostic build 156**. The two VENC0
modes each accept one tightly packed 320 × 256 NV12 picture per buffer and
produce an Annex B stream of keyframes. Releases 11 and 12 omit these diagnostics.
There is no automatic acceleration for Android apps, camera recording or
Linux playback from this work yet.

| Path | Result on the handset | Remaining work |
| --- | --- | --- |
| H.264 Baseline | 366 pictures verified on build 156 | Other sizes, predictive frames, quality, throughput and app support |
| HEVC Main | 366 pictures verified on build 156 | Same limits as H.264 |
| H.264, HEVC and VP9 decoding | The ARM32 service opened sessions and read 320 × 256 8-bit headers on build 153 | Program both decoder stages and verify completed pictures |
| JPEG | Two 128 × 128 encode and decode cycles on build 153, each 885 bytes with opposite luma patterns | Separate V4L2 engines with no dependency on VENC0 |

## How the encoder works

The first H.264 frame stalled when the rate-control processor tried to read
its workspace. The workspace lacked the program normally supplied by the
handset's codec library. The build now extracts a separate 0x8040-byte image
for each codec from the private `libvcodecdrv.so` cache. Both the packager
and the kernel verify the expected SHA-256 digest. Keep the library, staged
files, device logs and boot images out of Git.

The kernel V4L2 encoder loads the selected image on first use and sets up
its own DMA addresses. The VCU command inspector is a separate diagnostic.
It does not execute the ARM32 service's command lists. Running the encoder
requires neither `vpud` nor a userspace mapping of hardware registers.

## Prepare a diagnostic build

Follow the [build guide](build.md#collect-profile-specific-inputs) for the
verified handset cache. For Phonewave, set `RENO_VIDEO=1` when running
`phonewave.sh`. This includes both firmware files in the boot image.
With the matching kernel configuration and exported headers still in
`.work/denial/kernel-build`, stage the tools on the host from the project
root. Use an empty directory directly below `.work`.

```bash
T=docs-mt6889/reno5pro
mkdir -m 700 .work/video-stage
RENO_VIDEO=1 RENO_DISPLAY=phonewave bash "$T/video-tools.sh" .work/video-stage
```

The full stage uses the Android NDK, FFmpeg with x264, x265 and libvpx,
and the private service cache. For an encoder-only test on the video build,
copy just `usr/bin/test-venc` through the authenticated diagnostic session.
For all probes, copy the staged tree intact to a root-only directory at
`/run/video` on the phone. Use the same relative paths in both cases.
The timed `arch-video-test` ramdisk already includes the binaries and
uses PID 1 to run its own DMA and JPEG checks. Run `test-venc` manually.

## Verify real VENC0 output

On the phone, redirect stdout to binary files. The client locates the
`mt6885-venc` V4L2 node by name and checks format negotiation, invalid
buffers, timestamps, frame sequence, keyframe flags, drain and restart.

```bash
cd /run/video
./usr/bin/test-venc 2 h264 > smoke.h264
./usr/bin/test-venc 2 hevc > smoke.hevc
./usr/bin/test-venc 300 h264 > series.h264
./usr/bin/test-venc 300 hevc > series.hevc
./usr/bin/test-venc 64 h264 > dual.h264 &
first=$!
./usr/bin/test-venc 64 hevc > dual.hevc &
second=$!
wait "$first" && wait "$second"
```

Two file handles share a single hardware encoder. The driver serializes
jobs. Copy the six files to `.work/video-results/` on the host and check
each stream with an independent software decoder.

```bash
T=docs-mt6889/reno5pro
for codec in h264 hevc; do
    python3 "$T/check-venc.py" --codec "$codec" ".work/video-results/smoke.$codec" 2
    python3 "$T/check-venc.py" --codec "$codec" ".work/video-results/series.$codec" 300
    python3 "$T/check-venc.py" --codec "$codec" ".work/video-results/dual.$codec" 64
done
```

The expected upper and lower luma halves alternate between 48 and 208.
Both chroma planes should be 128. The checker rejects incorrect frame
counts, dimensions, picture types and mean absolute errors above eight
in any half or plane. Build 156 had zero error across all six streams.
VENC0 returned to runtime suspend with no reported encoder or IOMMU fault.
The test does not measure real-time frame rate.

## Check moving colour bars

This extra test has passed with host-generated reference streams. It still
needs a handset run. Create the source on the host and copy it to `/run/video`.

```bash
ffmpeg -nostdin -v error -f lavfi \
    -i 'smptebars=size=640x256:rate=30,crop=320:256:mod(n*64\,320):0,format=nv12' \
    -frames:v 30 -f rawvideo .work/bars.nv12
```

Run on the phone. The client reads 122,880 bytes for each picture and
rejects incomplete frames. The timestamps describe 30 fps input.

```bash
cd /run/video
./usr/bin/test-venc 30 h264 --stdin < bars.nv12 > bars.h264
./usr/bin/test-venc 30 hevc --stdin < bars.nv12 > bars.hevc
```

Copy the two output streams to `.work/` and compare the colour planes on
the host. This also checks frame order and the NV12 U/V component order.

```bash
for codec in h264 hevc; do
    python3 "$T/check-venc.py" --codec "$codec" --reference-nv12 .work/bars.nv12 \
        ".work/bars.$codec" 30
done
```

## Check the service and decoder headers

Run these sequentially as root on a Phonewave diagnostic build with the
full stage. Only one process may own `/dev/vcu` at a time. Use the probe
with the matching kernel from build 158 or later. It checks fresh kernel
log records during its own six-second session.

```bash
cd /run/video
./usr/bin/test-vcu-dma
./usr/bin/test-jpeg
VCU_TEST_CODEC=h264 VCU_INSPECT_NV12=1 bash ./vcu-probe.sh
VCU_TEST_CODEC=hevc VCU_INSPECT_NV12=1 bash ./vcu-probe.sh
VCU_TEST_CODEC=vp9 bash ./vcu-probe.sh
```

The DMA probe includes a read-only command inspection test. On the ARM64
emulator, the driver recognised 14 relative offsets used by the decoder
and rejected eight invalid offsets, including clock and SMI registers.
The inspector rejects execution even when every offset is valid.

In five host test cycles the service requested one 122,880-byte tiled
MT21S allocation per picture. The decoded picture buffer counts were 6
for H.264, 8 for HEVC and 20 for VP9 with these fixtures. The H.264 and
HEVC parameter sets were 30 and 79 bytes respectively. VP9 has no encoder
in this test. Equal byte counts do not make MT21S and linear NV12 interchangeable.

In host emulation the service could acknowledge a decode even when a
hardware wait failed. A hardware decode result requires complete LAT and
CORE processing, valid output in the expected layout, and a pixel comparison
against an independent decoder. No codec has passed that test yet.
