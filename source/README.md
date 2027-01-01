# Mining Fleet Suite

Local desktop dashboard and command line tools for CPU and GPU mining on your own Windows and Linux x64 computers. The dashboard shows worker state, recent hashrates, share counters and startup preferences.

**Check the payout account before starting.** The unMineable example uses the placeholder **REPLACE_ME**. Mining requires your own payout details. Replace the account and review both pool logins. The application never needs your wallet seed or private key.

![Mining Fleet dashboard with synthetic example workers](docs/overview.png)

[Preview](docs/index.html) · [Desktop integration](INTEGRATION.md) · [Security](SECURITY.md) · [Third-party notices](THIRD_PARTY.md)

## Desktop

Windows sources target regular CPython 3.14.11 x64 with Tk and experimental JIT. Linux sources retain Python 3.11+. Open **launch/Dashboard.cmd** on Windows or run `python3 fleet.py gui` on Linux.

1. Choose **This PC → Configuration**. Set a unique worker, payout account and separate CPU and GPU pools. Use host:port and a public login. Templates accept {account} and {worker}.
2. Check the selected miner releases. Review each publisher's license and hardware requirements before downloading.
3. **Start** runs the saved profile. **Light** limits the CPU to two threads. SRBMiner also uses intensity 12 and a cutoff of at most 70 °C. Closing the dashboard leaves active workers running.
4. **Pause until reboot** pauses until reboot or explicit start. **Stop until resumed** survives reboots and configuration changes. The suite's autostart is opt-in. On Windows it uses user login. On Linux it needs a systemd user manager.

Existing miner controllers use separate settings. Stop other controllers before switching. The suite does not kill unrelated processes.

## Profiles and measurement

The example combines XMRig RandomX and SRBMiner Quantus. Alternative GPU backends are OneZeroMiner and lolMiner. Select a compatible algorithm for the selected miner, pool and device. Only the SRBMiner adapter implements the temperature cutoff. Default pool connections use plain stratum. Use only public identifiers.

Run `python fleet.py --help` for command-line actions. Stop mining before benchmarking.

* `python fleet.py bench 2,3,4 --seconds 45` compares CPU thread counts offline. Check the median H/s and the actual huge-page allocation.
* `python fleet.py apply` writes the winner into the saved profile, XMRig settings and next launch plan. Configuration changes invalidate old results. This ranks throughput only.
* GPU Benchmark asks before a 180-second live test using real pool traffic and power. It measures the selected configuration. It leaves clocks and voltages unchanged.

Rates and counters depend on miner log formats. Verify actual payouts with the pool.

For SRBMiner Quantus the kernel setting accepts 0 (automatic), 1 (standard) or 2 (low-power variant for supported NVIDIA GPUs). Measure MH/s and watts for your own hardware. A lower kernel number is not an efficiency rating.

## Device management

Use only devices you own or administer. Each controller needs its own authorized SSH access. Check host fingerprints independently. The PC list uses the OS neighbor cache and may include printers or omit sleeping devices. Registration checks the selected hostname. Device registration, installation and starting work are separate decisions.

The interface supports Linux and Windows targets with OpenSSH and Python 3.11+. The target session must permit processes to outlive logout. Check the status after reconnecting. Reboots require existing operating system permissions. Remote configuration replaces the target settings. Device removal forgets the local entry only.

Legacy Linux mode displays existing systemd workers. Journal measurements may lag. Existing service updates stay with the original management tools. On these older targets the manual stop also disables the boot unit. Restore autostart separately if desired.

## Windows

Windows-Setup.ps1 reports the pagefile, lock-pages privilege, processor count, video drivers, power scheme and WinRing0 service status. Optional changes require administrator rights for the intended account. Preview changes with -WhatIf. Sign out and back in after granting the lock-pages privilege. Record custom pagefile settings before changing them.

## Testing and privacy

Run `python -m unittest -v` for offline tests. The optional Windows loopback test requires the primary miners and checks release metadata online.

Keep the user data directory `~/.mining-suite` private. To uninstall, turn off autostart, choose **Stop until resumed** and remove the program and user data when no longer needed. Review any extra privileges in Local Security Policy.

## GPU drivers

Select a machine and open **GPU drivers**. Linux reports the driver symlink of each display function in sysfs. Installed modules can be inactive. Windows reports the NVIDIA devices visible to nvidia-smi and provides optional project links. No USB installer runs.

### GP102 and GP106 on Linux

Open **GPU drivers** and choose **Install nvdriver**. This is a separate action from miner updates. The installer selects [PR #2180](https://github.com/nvdriver/nvdriver/pull/2180) on a GTX 1080 Ti (10de:1b06) or GTX 1060 6 GB (10de:1c03). It pins revision `fe271bee756bcda446bf0e07afb1d43bedee7b29`. Other cards keep the [0.4.0](https://github.com/nvdriver/nvdriver/releases/tag/v0.4.0) installation path. Check the active PCI binding with `python3 fleet.py driver-status`.

* Run `python3 fleet.py driver-install` as a regular Linux x86-64 user with existing non-interactive sudo, Python 3.11+ with the tar data filter, matching kernel headers, GCC, make, git, GNU patch, modinfo and rustup with Rust 1.100.0 and x86_64-unknown-none. Provide 4 GiB of build space. No reboot or automatic driver switch occurs.
* GP102 requires the proprietary NVIDIA 580.178.04 fallback driver with matching libraries and kernel object. On the tested Ubuntu system this came from `nvidia-kernel-source-580`. The app extracts and verifies 17 firmware files from the local object. A paired 1660 Ti also needs the matching `gsp_tu10x.bin` from `nvidia-firmware-580-580.178.04`. Firmware stays under the kernel-specific /opt profile, outside this repo. Missing or different artifacts stop the installation. Rerun after changing kernels.
* For an opt-in GPU-only session, first confirm your own account and configure SRBMiner with Quantus. Use **Pascal · Start Quantus with nvdriver** or `python3 fleet.py driver-quantus`. The tested pool endpoint is `quantus.unmineable.com:4444` over TLS. Use the regular **Pause until reboot** action to end the session. Starting a new normal session uses the regular configuration. The existing CPU configuration is preserved.
* This experimental path requires a dedicated systemd host with no graphical desktop, active GPU clients or legacy mining services, plus fuser, udevadm and NVIDIA utilities. The launcher supports one 1080 Ti and optionally one 1660 Ti (10de:2182). The paired setup was tested on Ubuntu 24.04.5 with 6.8.0-151-generic. Other combinations and board revisions are unverified. Legacy hosts can stage the profile but cannot start it from the new dashboard while managed by the old services.
* The display can go blank. The helper switches only the selected PCI functions, uses the private firmware directory during the session and drops privileges for the miner. GP102 Boost 3.0 and the P0 memory override stay off. The PMU fan curve is more aggressive under load. The 1660 Ti power cap is 70 W. **GP102 power limiting and watt telemetry were unavailable on the tested card.** The temperature guard stops the session at 75 °C or on a sensor error. Do not assume the previous NVIDIA power limits persist. The helper attempts to restore NVIDIA on normal stop or a handled error. A kernel hang or lost PCIe link may need a power cycle. Check your usual clocks, power and fan settings after a switch.
* `python3 fleet.py driver-stock` selects the stock profile for the next boot only on installations with the supported systemd condition.

### Launcher cleanup and log volumes

The Linux driver installer applies `rmapi-3827.patch` to known launcher hashes and checks the patched hash and self-test. Each invocation stages files in a private tmpfs mounted only after mount propagation is private. The empty, root-owned mountpoint `/run/nvdriver-rmapi-stage` can be reused. Explicit custom work directories remain caller-managed. This addresses [#3827](https://github.com/nvdriver/nvdriver/issues/3827) without scanning or deleting other temporary data.

Separately, on known Ubuntu rsyslog rules with /var/log mounted as tmpfs up to 128 MiB, the installer enables `mining-suite-logrotate.timer`. It checks every five minutes, rotates daily or above 6 MiB and retains four compressed rotations per log. Bursts can still fill a volume between checks. Other rule sets are left unchanged. Inspect with `systemctl status mining-suite-logrotate.timer`. Disable with `sudo systemctl disable --now mining-suite-logrotate.timer`. Original changed launcher, wrapper and rsyslog files are backed up under `/var/lib/mining-suite/rollback` before migration. Restore only matching files after stopping affected services.

## Opacra

Use **OPCA Pool** with a public payout address or **OPCA Solo** with a synchronized local opacrad. Install the node or register your own verified executable locally. Check status before starting. RPC stays on loopback port 29961. Start and synchronize an additional node locally on each backup computer. Automatic failover is unavailable. The suite does not need wallet seeds.

## Optional shared settings

Provision a private etcd v3 cluster separately. In ~/.mining-suite place cluster.json with a unique member name, group name and endpoints (an array of IPv4 strings). Supply server-ca.pem, control.pem and the private client key control.key locally. Each endpoint must serve the HTTPS v3 gateway on 12379 with an IP certificate and mandatory client authentication.

Run `python fleet.py sync` to refresh and `python fleet.py takeover` for an explicit change of editor. Only CPU mode, OPCA address, OPCA pool, CPU pool, algorithm and GPU pool participate. Access credentials, device tuning and start/stop state stay local. The editor reads the current revision before a takeover. Conflicting writes fail. Clients converge at their next successful sync. Restart a running miner explicitly to apply changed settings. A five-voter cluster needs three votes. Two voters require both online. Losing the editor does not trigger an automatic transfer.

### Device settings and Optimize GPU

Start with **Devices & startup**. The selector defaults to this computer. The app reads the selected machine again before applying settings. The master check uses the current group revision. SSH access is the trust boundary. Only grant it to trusted administrators. A user with direct administrative access can change the machine independently of this UI.

The app starts at desktop login through Windows Startup or a Linux XDG autostart entry. Linux GUI use requires Tk and a graphical login. Headless mining uses its own service. Existing service installations keep their own account and thread settings. They support mining autostart and a lower GPU stop temperature on next miner start. Suite targets allow editing the miner settings. Change shared pool fields locally on the master.

* Pick **Optimize GPU** beside an NVIDIA card. Hover over a name for details. The catalog uses the target OS, NVIDIA PCI and subsystem IDs, laptop name, driver and topology. IDs from [NVIDIA](https://github.com/NVIDIA/open-gpu-kernel-modules/blob/main/README.md) label hardware. They do not certify support. Unknown cards default to no recommendations. The VBIOS is displayed for manual matching.
* Project links and exclusion groups live in gpu_projects.json. Model labels and pinned release URLs, sizes and SHA-256 digests live in gpu_models.json. Choose one alternative per group. Driver replacements also exclude early tensor modules. These checks apply to the current plan. They cannot detect every pre-existing boot patch.
* **Copy plan** copies the selection and upstream links. **Install** processes only the automatic entries for the selected GPU. Portable files go into ~/.mining-suite/gpu-tools. Confirm Windows Green Curve setup on the target desktop. No executable is bundled. The optional Linux nvdriver build is a host-level operation. A failed step stops the queue. Installed packages remain.
* The app does not flash VBIOS, edit UEFI, disable OS security, combine unknown binary patches or change voltages. Manual options are research leads. No hashrate improvement is assumed.
* Linux boot selection requires the existing managed nvdriver-pr184 or nvdriver-pr184-tu116 systemd profile with a stock fallback. Only the mapped 1660 Ti is switchable there. Applying a change can request a reboot in one minute. Check the active binding and shares after boot. Experimental Pascal sessions do not persist across reboot.

### GTX 1060 6 GB lab note

The [pinned PR](https://github.com/nvdriver/nvdriver/pull/2180) needs the local proprietary 580.178.04 object under /usr/src/nvidia-580.178.04/nvidia/nv-kernel.o_binary or ~/.mining-suite/firmware-source/nv-kernel.o_binary. The installer validates it, invokes the upstream GP106 extractor and verifies the resulting firmware tree. Keep the system linux-firmware package installed. The tested GP106 host uses NVIDIA 580.196.07 for fallback and userspace.

At 6144 MiB the pinned branch reserves 0x04bf0000 bytes, too little for its 128 MiB signed-runtime shadow offset. The session applies a per-PCI ceiling of 6016 MiB on 10de:1c03 only. This changes the reserve calculation without changing the physical card. It is a workaround for this revision, not a permanent firmware patch. CUDA initialized and Quantus ran at boot clocks. Power limiting and telemetry were unavailable. Leave the stock driver selected for normal use.

### Windows build

See WINDOWS314.md for the isolated CPython 3.14.11 x64 build. Keep the complete dist/MiningFleet folder together. MiningFleet.exe runs the same dashboard and worker code. SSH targets still require Python 3.11 or newer.

## VBIOS and tools

In Devices & startup, select a card and open Optimize GPU → VBIOS & Tools. The local comparison checks identifiers and memory codes. It cannot verify signatures, board revision or flash compatibility. External references open on request. The app includes no ROMs or flashing utilities.

## Desktop tour

The captures show the real desktop application with simulated computers, rates and shares. They are not benchmarks. Select General → Language to switch between English, German, Turkish and Arabic. Reopen the dashboard after a change. The command line, third-party logs and low-level diagnostics use their original wording.

![Profile tabs](docs/profiles.gif)

![Language settings](docs/languages.gif)

## Licensing status

The [PolyForm Noncommercial License 1.0.0](LICENSE-DRAFT.md) applies to original project code. Third-party components retain their own terms.

## Private R3 validation build (0.1.2)

The private Windows x64 build uses MiningFleet-<app-version>-x64.exe for both offline installation and upgrades. Run it with --version to see the internal updater version. Close the application and miners first. Choose 1 to preview, or 3 to locate a custom MiningFleet directory. Verify the destination before typing UPDATE. Option 7 restores the previous program files with ROLLBACK. The profile in %USERPROFILE%/.mining-suite remains in place. No public release.

For offline smoke tests use Linux/Portable/MiningFleet/MiningFleet --version, --cli commands, --cli capabilities, --mcp, --cli mcp or --check-ui. Keep _internal next to the executable. The desktop needs X11 and system TrueType fonts such as DejaVu Sans. The separate Linux/MiningFleet launcher uses Python 3.11+ and Source. No elevation required.

Build from Source using a clean x64 virtual environment with Astral python-build-standalone 3.13.18+20261215 (install_only_stripped), PyInstaller 6.22.3, pyinstaller-hooks-contrib 2026.11, setuptools 84.2.1, packaging 26.4 and altgraph 0.17.5. Run python build_linux.py /absolute/new-output. Preserve Notices and the distribution license texts. Run python -m unittest without FLEET_SMOKE. Windows build instructions are in INTEGRATION.md.

## Optional offline migration

From Source with Python 3.11 or newer, preview first. Add --apply at the end only after checking provenance and the proposed destinations. These commands do not start a miner, run SSH, retrieve a release or change an executable. They may create local lock files. Use a private profile and stop other suite sessions before migration.

- `python migrate.py miner xmrig ARCHIVE SHA256` checks the retained original archive against an independently authenticated archive digest, the existing release metadata and the installed executable. Substitute the miner identifier shown by `python migrate.py miner --help`. If the archive or trustworthy checksum is unavailable, use the normal explicit verified update after reviewing the release.
- `python migrate.py node SHA256` checks an existing opacrad registration against an independently authenticated executable digest. If the old path or hash is missing, register the node manually after verifying it.
- `python migrate.py ssh lab rig2` previews selected literal aliases from ~/.ssh/config. Use --source FILE to select a minimal config. The importer rejects global settings, patterns, repeated directives, includes, command hooks and unsupported options throughout the file. It accepts Host, HostName, User, Port, HostKeyAlias, IdentitiesOnly and simple IdentityFile references under ~/.ssh/. It never reads key contents. Existing ssh.conf is never overwritten. Review fingerprints independently.

The migration helper is local to the source tree. No remote command, MCP tool, automatic migration or startup action is added. See SECURITY.md. Linux requires the reviewed Tcl, Tk and libpython shared objects from the private package in the dedicated build runtime before freezing. See Review/Tk-Build.md and Review/OpenSSL.md.

### Private verification package

In a separate Linux test account with an isolated Xvfb display, Tk, TrueType fonts, pytest 9.2.0 and coverage.py 7.18.1, run `sh Review/Check-Coverage.sh` from the full archive root. The check compares measured Python files against the application sources and requires every measured statement and branch to be covered. Native Windows execution and live hardware still need independent verification. The supplied Windows binaries are the older R3 comparison copies.

### Private Windows security build

For a rebuild use an isolated copy of the reviewed Windows x64 Python environment. Copy libcrypto-3-x64.dll, libssl-3-x64.dll and zlib1.dll from Windows/_internal in the verified private archive into that copy's DLLs directory before running Build-Updater.ps1 with -BuildPython. Never overwrite a system Python installation. Both PyInstaller specifications check the library digests against security/runtime.json. The installer includes the complete application. Close the running desktop before updating. See security/README.md for the private checks and Review/OpenSSL.md for the upstream fixes.
