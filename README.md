# Mining Fleet Suite

[![Latest release](https://img.shields.io/github/v/release/oktay-du/Mining-Fleet-Suite)](https://github.com/oktay-du/Mining-Fleet-Suite/releases/latest) [![Downloads](https://img.shields.io/github/downloads/oktay-du/Mining-Fleet-Suite/total)](https://github.com/oktay-du/Mining-Fleet-Suite/releases) [![Windows installer](https://github.com/oktay-du/Mining-Fleet-Suite/actions/workflows/sharedsetup.yml/badge.svg?branch=main)](https://github.com/oktay-du/Mining-Fleet-Suite/actions/workflows/sharedsetup.yml) [![Security policy](https://img.shields.io/badge/security-policy-475569)](https://github.com/oktay-du/Mining-Fleet-Suite/security/policy)

**Manage Windows and Linux mining workers**

Compare hashrates and accepted shares by computer. Configure CPU and GPU pools independently and decide which workers start automatically.

[Windows x64 · EXE](https://github.com/oktay-du/Mining-Fleet-Suite/releases/download/v0.1.5-build.5/MiningFleet-0.1.5-x64.exe) · [Debian · DEB](https://github.com/oktay-du/Mining-Fleet-Suite/releases/download/v0.1.5-build.5/mining-fleet_0.1.5-5_all.deb)

[Website](https://oktay-du.github.io/Mining-Fleet-Suite/) · [Release v0.1.5-build.5](https://github.com/oktay-du/Mining-Fleet-Suite/releases/tag/v0.1.5-build.5) · [SHA-256](https://github.com/oktay-du/Mining-Fleet-Suite/releases/download/v0.1.5-build.5/SHA256SUMS.txt) · [Deutsch](https://oktay-du.github.io/Mining-Fleet-Suite/)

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
