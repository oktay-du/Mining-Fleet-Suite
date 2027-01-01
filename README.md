# Mining Fleet Suite

[![Latest release](https://img.shields.io/github/v/release/oktay-du/Mining-Fleet-Suite)](https://github.com/oktay-du/Mining-Fleet-Suite/releases/latest) [![Downloads](https://img.shields.io/github/downloads/oktay-du/Mining-Fleet-Suite/total)](https://github.com/oktay-du/Mining-Fleet-Suite/releases) [![Windows installer](https://github.com/oktay-du/Mining-Fleet-Suite/actions/workflows/sharedsetup.yml/badge.svg?branch=main)](https://github.com/oktay-du/Mining-Fleet-Suite/actions/workflows/sharedsetup.yml) [![Security policy](https://img.shields.io/badge/security-policy-475569)](https://github.com/oktay-du/Mining-Fleet-Suite/security/policy)

**Manage Windows and Linux mining workers**

Compare hashrates and accepted shares by computer. Configure CPU and GPU pools independently and decide which workers start automatically.

[Windows x64 · EXE](https://github.com/oktay-du/Mining-Fleet-Suite/releases/download/v0.1.5-build.5/MiningFleet-0.1.5-x64.exe) · [Debian · DEB](https://github.com/oktay-du/Mining-Fleet-Suite/releases/download/v0.1.5-build.5/mining-fleet_0.1.5-5_all.deb)

[Website](https://oktay-du.github.io/Mining-Fleet-Suite/) · [Release v0.1.5-build.5](https://github.com/oktay-du/Mining-Fleet-Suite/releases/tag/v0.1.5-build.5) · [SHA-256](https://github.com/oktay-du/Mining-Fleet-Suite/releases/download/v0.1.5-build.5/SHA256SUMS.txt) · [Deutsch](https://oktay-du.github.io/Mining-Fleet-Suite/)

## Features · What you can do with Mining Fleet Suite

<details>
<summary>Connect a second PC and check its status</summary>
<p>Register a Windows or Linux worker over SSH, then select it to see its last report, current hashrate and accepted or rejected shares. The counters come from miner logs. Check the pool for the actual payout.</p>
</details>

<details>
<summary>Choose separate CPU and GPU pools</summary>
<p>Give each worker a unique name and set the pool and payout login for each device. Start the saved profile or choose Light to use at most two CPU threads. Miner software is a separate download.</p>
</details>

<details>
<summary>Pause for one session or stop across reboots</summary>
<p>Closing the dashboard leaves miners running. Choose Pause until reboot for a temporary break or Stop until resumed to wait for a manual start. On legacy Linux workers, check the boot service separately after stopping.</p>
</details>

<details>
<summary>Compare CPU thread counts and test a GPU profile</summary>
<p>Stop mining before a test. The offline CPU test ranks thread counts by median hashrate. The GPU test runs the selected profile against a real pool after confirmation. It uses electricity and network traffic and leaves clock and voltage settings unchanged.</p>
</details>

<details>
<summary>Read the miner status from a terminal or an AI client</summary>
<p>From the Windows installation folder, run <code>.\MiningFleet.exe --cli commands</code> to list commands or <code>.\MiningFleet.exe --cli call fleet-status</code> for a local status report. For an AI client, set <code>MiningFleet.exe</code> as the program and <code>--mcp</code> as its argument. The client can call <code>fleet_status</code> over standard input and output. MCP cannot start a miner or change drivers.</p>
<p>On Debian, <code>mining-fleet status</code> shows local activity. The CLI can start and stop a configured miner. The MCP interface is read-only.</p>
</details>

<details>
<summary>Manage the app across Windows PCs on your home network</summary>
<p><a href="https://github.com/oktay-du/SharedSetup#what-sharedsetup-handles">SharedSetup Network</a> gives an AI client a common set of controls for six apps. Enable the optional component on each Windows PC and pair the computers with local permission. Select the target PC explicitly to check the installation, open Mining Fleet Suite or change whether the app opens at sign-in.</p>
<p>Opening the dashboard and starting a miner are separate actions. Use Mining Fleet’s own worker controls for mining jobs. SharedApps calls such as <code>apps_call</code> use the local app’s permissions and run on the PC hosting the bridge.</p>
</details>

[![Mining Fleet Suite · Windows](docs/images/fleet-view-1.png)](https://oktay-du.github.io/Mining-Fleet-Suite/#tour)

## Windows

Run the EXE and review the destination and licenses in SharedSetup. The installer includes the desktop, CLI and MCP server. To update, back up your settings, close the app and run the new EXE. Clear **SharedSetup Network** if you do not want its optional per-user startup component.

Connect one worker first. Review the pool address, payment address and power use before starting it. Miner programs and provider accounts are separate.

Run these separately in PowerShell from the installation folder. The second command starts the app’s stdio MCP server.

```powershell
& ".\MiningFleet.exe" --cli commands
& ".\MiningFleet.exe" --mcp
```

## Debian

The CLI manages workers. The MCP server is read-only. Use the CLI to start or stop a configured miner.

```sh
sudo apt install ./mining-fleet_0.1.5-5_all.deb
mining-fleet commands
mining-fleet mcp
```

[Debian · CLI & MCP](packaging-deb/HOWTO.md)

<details>
<summary>Install or update from the CLI or an MCP client</summary>

From the download folder, review the plan for an empty destination.

```powershell
$setup = ".\MiningFleet-0.1.5-x64.exe"
$ziel = "$env:LOCALAPPDATA\Programs\MiningFleet"
$env:SHAREDSETUP_REPORT = "$env:TEMP\fleet-plan.txt"
Start-Process $setup -Wait -ArgumentList "--plan install `"$ziel`" --no-network"
Get-Content $env:SHAREDSETUP_REPORT
```

Run the next command only after reviewing the plan and accepting the licenses shown in the wizard.

```powershell
Start-Process $setup -Wait -PassThru -ArgumentList "--apply install `"$ziel`" --confirm --accept --no-network"
```

To update, use the registered directory and replace `install` with `update` in both commands. For MCP, launch the downloaded installer with `--setup-mcp`. `setup_plan` identifies the operation. `setup_install` / `setup_update` apply it after local review and confirmation.

</details>

<details>
<summary>Source and packaging</summary>

Every Windows release must be an installable SharedSetup EXE. Validate the desktop, CLI, MCP and runtime files against the pinned [SharedSetup catalog](https://github.com/oktay-du/SharedSetup/tree/fa5fb37b516e22ccc8295265cbfc7be0e0c46109/catalog). The Debian builder reads the same repository using `SHAREDSETUP_COMMIT=fa5fb37b516e22ccc8295265cbfc7be0e0c46109`.

[Source build](source/BUILD.md)

</details>

[License](LICENSE) · [Issues](https://github.com/oktay-du/Mining-Fleet-Suite/issues) · [Security](https://github.com/oktay-du/Mining-Fleet-Suite/security/policy)
