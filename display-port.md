# From LK scanout to DRM on CPH2201

[Overview](README.md) · [Hardware results](hardware.md) · [Validation](validation.md)

The CPH2201 runs two display implementations. Both start with the panel
already active in LK. The fixed-mode driver copies console damage into
LK's scanout buffers. The v2 profiles use the MediaTek DRM driver and the
OPPO ANA6705 panel driver. Use the v2 profile for refresh and resume work.

## Current driver and mode selection

The panel driver in `drivers/gpu/drm/panel/panel-oppo-ana6705.c` registers
a four-lane command-mode DSI panel. It keeps LK's reset state, enables
LDO3 and begins with the panel marked prepared and enabled. The initial
modeset can inherit the bootloader brightness. The driver implements
preparation, mode switching and brightness control for later transitions.

| Panel mode | DRM clock | Panel setting | Evidence |
| --- | --- | --- | --- |
| 1080 × 2400, 60 Hz | 167670 kHz | Preferred, command 0x60 with 0x00 | Boot 126 measured 60.22 Hz and 16.61 ms median vblank interval after wake |
| 1080 × 2400, 90 Hz | 251505 kHz | Alternate, command 0x60 with 0x10 | Boot 126 measured 90.28 Hz and 11.08 ms median vblank interval |

The driver programs the scan rate after each panel reset. The nominal
pixel clock follows the 1150 × 2430 totals. The older 163530 kHz value
made KMS report 58.519 Hz. Correcting that value alone did not fix
scrolling after wake.

On boot 125, switching from 60 to 90 Hz left the DSI link at 418 Mbps per
lane. The panel produced 90 tearing-effect (TE) pulses per second while
only 45 updates reached the display. Waking at 90 Hz brought up the link
at 830 Mbps and updates reached 90 per second. Returning to 60 Hz kept
the faster link until the next wake, when scrolling became choppy again.
Boot 126 uses 830 Mbps per lane for both modes. The owner confirmed smooth
60 Hz wake and no top-edge artifact on a direct switch to 90 Hz. A full
modeset still briefly blanks the display. Power use at 60 Hz has not been
compared with the lower link rate.

## Front camera and always-on display

Both project 20255 display overlays give `config_mainBuiltInDisplayCutout`
as `M -540,0 L -540,107 L -390,107 L -390,0 Z`. Android counts horizontal
coordinates from the panel center. That path reserves the first 150 by
107 pixels in the top left. In `my_product/build.prop`, both
`ro.oppo.screenhole.positon` and `ro.oplus.display.screenhole.positon`
give the smaller camera bounds `67,37:130,100`. Phonewave uses the center
of this box at (98.5, 68.5) and a radius of 31.5 pixels on the upright
1080 by 2400 display. Denial reads `/etc/denial/front-camera.json` at
session startup. Check the clock and island with any manual offsets at zero.

The Phonewave profile `denial/ambient-display.json` names `DSI-1` and
`/sys/module/panel_oppo_ana6705/parameters/ambient`. Denial draws the lock
screen frame, fades to a raw brightness of 35 and arms the switch before
turning off scanout. The panel uses its fixed 10-nit setting while it holds
that frame. The next prepare restores the normal oscillator and selected
refresh rate, including on a minute update. With the switch clear, normal
blanking sends display-off and sleep-in. Fingerprint illumination also
forces a full blank if still active during teardown.

Run `python3 docs-mt6889/reno5pro/check-ana6705-aod.py` from the workspace
to check the callbacks against a mock DSI bus. On hardware, lock at each
refresh rate, wait for the clock to advance, then wake by power key and
fingerprint separately. Check for flashes and stale frames. To test normal
blanking, disable both always-on display and fingerprint while dark. A
successful switch write alone cannot verify the picture or power draw.

### Display-off completion and fingerprint wake

On boot 209 the owner confirmed the clock, wake and camera placement.
During the first 32 display-off transitions, Denial waited five seconds
each time for a missing DRM event. Fingerprint requests in that window
could expire. The v2 driver processes planes only for active CRTCs, so a
disable event stayed on the inactive CRTC state after scanout stopped.

Kernel commit `4beb4b4e9` sends the outstanding event after vblank stops.
An active modeset still reports its first new frame through the normal
vblank path. With Denial 0.7.15 on boot 210, the first 21 display-off
requests completed in 54–80 ms with no timeouts. This measures the DRM
request itself and excludes the shell animation before the request.

To check a future build, lock the phone, use the fingerprint reader soon
after the clock appears and let the clock refresh at least once. Check
the compositor log for a completion after each display-off request.

```sh
journalctl -b _COMM=deniald --no-pager -o cat |
    grep -E 'KMS finished powering off|KMS never said|fingerprint local illumination'
```

## Reproducing the display checks

1. Build `arch-v2-test` with `TEST_S2IDLE=0` for continuous display. Watch
   the countdown through unused regulator cleanup and the three video
   power cycles. Check for fresh vblank samples and unchanged brightness.
2. Repeat with `TEST_S2IDLE=1`. Expect a device test, an RTC wake and a
   brightness dip. Require a new frame completion on each enable, renewed
   TE after resume and brightness readbacks of 400 and 640.
3. In Denial, switch directly from 60 to 90 Hz during an animation. Compare
   the mode from denialctl outputs, the TE log in dmesg and the display
   mutex interrupt count over several seconds of continuous motion.
   Static content needs few updates in command mode. Repeat after screen
   sleep and wake at each rate. Watch the top edge during scrolling. The
   RAM shell checker targets the preferred 60 Hz mode.

Use the [boot guide](boot.md) for testing and restoration. The remaining
notes explain the source material and the original register mapping.

## What the five reference commits supply

| Commit | Effect on the display port |
| --- | --- |
| c5d93af33 | Switches the MediaTek DRM build to mediatek_v2 and MML when DRM_MEDIATEK_V2 is selected. Includes a K10A panel and unrelated Panfrost changes. |
| 5846e68d7 | Adds the vendor CMDQ mailbox, helpers and platform files among hundreds of other drivers. Its misc/mediatek/iommu contribution is a debug header. |
| 9380280fb | Adds vendor interfaces for GCE, MML, mailbox, SMI and display. Event numbers and mailbox cells must agree with the driver that consumes them. |
| dc1766e4d | Builds mtk-smi-downstream.c with DRM_MEDIATEK_V2 and changes the legacy driver. Also touches RPMsg, PHY, wakeup and other platform code. |
| 6aa9f2217 | Clears a newly allocated DRM fbdev DMA buffer before its first scanout. The LK console already has a visible buffer. Clearing that buffer would erase the console. |

The later 7f9b2f9a2 removes the MT6895 CMDQ platform file, MML topology
and binding headers. The MMSYS routing tables, mutex and SoC mailbox are
in 8c12d03a1. The board description and shutdown workaround also live
outside the five commits, in 71f426d61 and 38648736c. The diff from
b3bcf04de to db705ec9e leaves drivers/iommu and drivers/mailbox unchanged.
The extended GCE driver lives under drivers/misc/mediatek/cmdq/mailbox.

## Hardware and interfaces

* In mediatek_v2/mtk_drm_drv.c, mt6885_mtk_ddp_main and its dual path
  describe paired overlays, RDMA and colour stages. On CPH2201 the active
  OVL0_2L and OVL1_2L are at 0x14001000 and 0x14101000. The two pipes
  share DSI0 at 0x1400e000. MMSYS is at 0x14116000, the mutex is at
  0x14117000 and the DSC wrapper is at 0x14124000.
* The OPPO 4.19 driver in drivers/gpu/drm/panel, named
  oplus20131_samsung_ana6705_1080p_dsi_cmd.c, defines a 1080 by 2400
  command-mode panel with two 540 by 30 DSC slices per slice row. Its
  two mode clocks are 163530 and 251505 kHz. The first is preferred.
  The live panel node uses GPIOs 41, 42 and 29 for PM enable, reset and
  bias, respectively, plus MT6360 LDO3 at 3 V. The v2 driver adopts the
  initial LK state and programs the panel on later transitions.
* OPPO and MT6891 use GCE v4 with 24 threads and address shift 3 for
  MT6885. MT6891 selects v5 for MT6895. The display engine is at
  0x10228000 on SPI 203 and the media engine is at 0x10318000 on SPI 205.
  Vendor mailbox clients specify thread, timeout and priority. The 7.4
  mailbox binding takes thread and priority. A copied three-cell entry
  would give the timeout field the wrong meaning. The SoC mailbox and
  RPMsg transport are separate from display CMDQ.
* The fixed-mode build binds the 7.4 SMI common driver and two display
  larbs. The v2 build selects the downstream implementation. Keep a single owner for each block. The MT6893 IOMMU
  driver in 7.4 expects mediatek,mt6893-iommu-mm. The downstream
  mediatek,iommu_v0 nodes do not establish an equivalent mapping. Verify
  port IDs, address windows and buffer reachability before enabling
  translation on either live overlay. A registered SMI driver alone
  gives no evidence of IOMMU translation.

## Earlier handoff results

Boots 26 and 27 confirmed display GCE interrupts and bounded DSI0 frame
completion waits. They completed all 30 and 29 transfers respectively,
including updates after suspend-to-idle. Boot 31 recorded 340 completions
for 340 transfers on the fixed-mode path. These counts belong to the LK
scanout implementation. The v2 driver has separate frame and TE checks.
