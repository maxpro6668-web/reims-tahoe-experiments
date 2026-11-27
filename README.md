# Reims on Windows: Tahoe experiments

These experiments accompany [Reims discussion #187](https://github.com/steelbrain/reims-vgpu/discussions/187). The test host was a Lenovo 83ML with an Intel Core Ultra 5 225H, Arc 130T, and Windows 11 Pro. The Intel macOS Tahoe 26.7.3 guest ran on QEMU/WHPX with 8 vCPUs and 12 GB RAM.

| Area | Result |
| --- | --- |
| Video | Some App Store artwork and videos showed green/magenta stripes. Disabling the hardware video path stopped the stripes in the scenes retested, with Metal still available. An earlier run logged `VK_ERROR_DEVICE_LOST`; a common cause has not been established. |
| Performance | Geekbench 6.7.0 recorded 2,236 single-core, 8,881 multi-core, and 20,204 Metal in individual runs. |
| Input and display | Single-display use felt responsive. Some apps stopped responding to clicks in dual-display mode. Two-finger scrolling worked; three-finger gestures did not. |
| Networking | Tahoe obtained its own IPv4 DHCP lease on wired Ethernet and on a Wi-Fi hotspot. Windows-to-guest ping timed out in the wired test. Independent LAN ingress and throughput remain unverified. |
| Clipboard | Bidirectional plain text and Finder-to-Explorer paste of one regular file worked. The user reported success after a restart. Folder, multi-file, and Windows-to-macOS file transfer are outside this prototype's scope. |

## Patches and prototypes

- **Video workaround:** Apply `reims-disable-hardware-video.patch` to Reims commit `f83b1ed0ce9989db78dedf7951dd01d59e25fdd4`. Rebuild the Reims graphics library and QEMU integration. Restart the guest with `REIMS_VGPU_DISABLE_HW_VIDEO=1` in its QEMU environment to exercise the workaround.
- **LAN:** Apply `reims-windows-lan-backend.patch` to Reims commit `924d0272461471a84800fa6d33b130f55411ea3e`. It opts into QEMU's loopback UDP backend when `REIMS_CTL_LAN_RELAY=1`. `Get-TahoeUplink.ps1` selects the active physical IPv4 default route by metric. Start `tahoe-lan.py` with the adapter GUID, host and guest MAC addresses, `--listen 47871 --qemu 47872`, and `--wireless` for Wi-Fi. Npcap must already be available. Use only networks where a guest DHCP client is permitted.
- **Clipboard:** Run `clipboard-bridge.py` with Python 3.13 or later on Windows, and run `Tahoe-Clipboard-Windows.ps1` under PowerShell 7 with `-STA`. In the guest user session, run `osascript -l JavaScript Tahoe-Clipboard-Mac.js`. The guest needs a secondary QEMU user-network NIC on `10.123.77.0/24` for the helpers to reach the host loopback service through `10.123.77.2:18762`. Keep the normal network adapter preferred for default routing. The subnet and ports are prototype defaults. Clipboard sync observes copies while both helpers are active, and copied files are staged in the host user's Downloads folder.

These are experimental source snapshots. The repository includes no VM images, firmware binaries, drivers, installation packages, or raw logs. The patches identify their upstream bases and retain the upstream notice requirements. The standalone prototype scripts are provided under GPL-2.0-or-later. See [COPYING](COPYING) and the [upstream Reims license](https://github.com/steelbrain/reims-vgpu/blob/master/LICENSE).
