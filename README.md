# Mining Fleet Suite

[![Latest release](https://img.shields.io/github/v/release/oktay-du/Mining-Fleet-Suite)](https://github.com/oktay-du/Mining-Fleet-Suite/releases/latest) [![Downloads](https://img.shields.io/github/downloads/oktay-du/Mining-Fleet-Suite/total)](https://github.com/oktay-du/Mining-Fleet-Suite/releases) [![Windows installer](https://github.com/oktay-du/Mining-Fleet-Suite/actions/workflows/sharedsetup.yml/badge.svg?branch=main)](https://github.com/oktay-du/Mining-Fleet-Suite/actions/workflows/sharedsetup.yml) [![Security policy](https://img.shields.io/badge/security-policy-475569)](https://github.com/oktay-du/Mining-Fleet-Suite/security/policy)

[![Mining Fleet Suite · Run your mining fleet from one PC](docs/images/fleet-cover.png)](https://oktay-du.github.io/Mining-Fleet-Suite/)

**Run your mining fleet from one PC.** Manage Windows and Linux workers together. Set separate pools for CPUs and GPUs, compare hashrates and check accepted shares by worker.

[Project website](https://oktay-du.github.io/Mining-Fleet-Suite/) · [Releases](https://github.com/oktay-du/Mining-Fleet-Suite/releases) · [Security policy](SECURITY.md) · [Source](source/) · [Build guide](source/BUILD.md)

[**Download for Windows x64 · v0.1.5**](https://github.com/oktay-du/Mining-Fleet-Suite/releases/download/v0.1.5/MiningFleet-0.1.5-x64.exe) · [SHA-256 checksums](https://github.com/oktay-du/Mining-Fleet-Suite/releases/download/v0.1.5/SHA256SUMS.txt)

**Windows 0.1.5.** Review worker status, configuration and runtime readiness. Miner programs are separate downloads. Check the software licenses, hardware limits and payout settings before starting a worker. No live mining was used for the Windows installation check. The installer is unsigned. Verify its SHA-256 before running it. The public source snapshot and the packaged Windows build are versioned separately.

## Explore the fleet

1. **Read the overview.** Check which workers are active, how recently they reported and whether any need attention.
2. **Inspect one computer.** Select a registered computer and review its device list. Verify the target before applying any change.
3. **Review startup behavior.** Keep automatic startup off until the machine owner has explicitly agreed. Manage only devices you are authorized to operate.

## Desktop tour

Interface preview from version 0.1.2 with simulated workers and illustrative readings. No mining jobs were started. The displayed numbers are not performance estimates.

![Mining Fleet Suite · worker overview, devices and startup, general preferences](docs/images/fleet-walkthrough.gif)

[Worker overview](docs/images/fleet-view-1.png) · [Devices and startup](docs/images/fleet-view-2.png) · [General preferences](docs/images/fleet-view-3.png)

## Downloads and privacy

Run the EXE for a new installation or an update. Back up profiles first. If setup cannot verify an old installation, use a separate empty folder. Keep profiles, credentials, personal files and diagnostic logs private. Use synthetic examples in issue reports.

## License

Original material in this repository is available under [PolyForm Noncommercial 1.0.0](LICENSE). Third-party software retains its own terms.
