# Desktop integration 2.1

The navigation shares eight settings pages across apps. Mining profiles, startup settings and SSH registration stay separate. Escape and Alt+Left go back. F1 opens help. The interface stores local preferences in ~/.mining-suite/desktop-ui.json separately from mining configuration. Choose General → Language and reopen the dashboard. English is the fallback. Driver output, miner logs, API errors and command names stay in their original language.

## Windows first, Linux supported

Run Windows/MiningFleet.exe on Windows x64 or bash Linux/MiningFleet on Linux x64. Both accept --version, --cli commands and --mcp (equivalent to --cli mcp). MCP uses UTF-8 JSON-RPC over standard input/output. Launch the desktop with no arguments. Linux needs Python 3.11 or later and Tk for the desktop. The Windows curve setup file requires manual review and launch after downloading.

## Local access

    python fleet.py --cli commands
    python fleet.py --cli schema ui-navigate
    python fleet.py --cli ui-current

The standard I/O interface exposes diagnostics and navigation. It cannot start mining, install software or change drivers. AI access starts disabled. A manual health check uses loopback port 7861. Optional NeuralSplice model listing and chat use http://127.0.0.1:18092/v1. Chat also requires the existing GPU reservation check on port 7861. Only submit text you intend to share with your local service. The service controls further processing. Model requests check availability and hold the local runner lock. The linked service exposes status only. Exclusive GPU benchmarks are deferred while local AI integration is enabled. No cross-application reservation is claimed. MCP requires additional explicit permission.

## Windows offline installation

The regular Windows build uses the verified SharedSetup engine from
`packaging/sharedsetup-pin.json`. From a clean checkout, run
`./Build-Updater.ps1 -BuildPython <verified-cp314-python>` in PowerShell 7.2+.
The setup and its build lock land beside the application directory in `dist`.
Use `-PrepareOnly` to skip the desktop UI probe in the build. Use
`-CheckEngine` on opening the workspace or from a private daily job to compare
the approved pin with the current stable release. Review a new tag and both
hashes, update the pin, commit the change and rebuild the application and setup.
Keep the last installer and lock outside the payload. See `packaging/mining-fleet.md`.

The old offline build is available through `Build-LegacyUpdater.ps1` for
maintenance of previous layouts. It is separate from the SharedSetup package.
The commands below apply to the legacy updater only.

    Updater.exe --version
    Updater.exe --self-test
    Updater.exe --check --root "D:\Apps\MiningFleet"
    Updater.exe --root "D:\Apps\MiningFleet"
    Updater.exe --root "D:\Apps\MiningFleet" --rollback

Close processes using the target folder before an update. Use a new folder or a dedicated installation with no extra or edited files. Confirm with UPDATE, or ROLLBACK to restore the previous installation when available. The installer keeps one previous version. Desktop shortcuts are optional.

The GitHub repository name is provisional. Online installation remains disabled pending verification of a real release and its signing key. Test with a separate Linux machine and a local model before production use.

## SharedSetup v3 client (development)

The Windows host checks the Registry64 machine policy before consulting legacy
PythonCore keys. Any existing or inaccessible PythonApproval selects the
pinned bundled runtime. An absent policy retains the previous PythonCore
hash checks and bundled fallback. No registry, profile or environment changes
are required. The GUI, CLI, stdio MCP server and local worker share this host.

Read sharedSetupV3 from the capabilities command or runtime diagnostics.
The client reads HKLM\SOFTWARE\App-Verbund\SharedSetup\v3, value PythonApproval
(REG_SZ). It validates the exact v3 envelope and checks the base executable
and DLL hashes. It never imports or starts the AI or training profiles.
Only base is a client role. Approval describes the local policy and base
files. Verified requires the current process to run the approved DLL with
the specified CPython, GIL and JIT. A bundled copy can therefore report
approved and false. Public capabilities omit paths and hashes. The local
runtime diagnostic still includes the DLL location for troubleshooting.

The GUI exposes the status in interface settings. Both local AI and MCP AI
permissions are necessary for the MCP health command. No fleet state, miner
credentials, SSH registration, service or GPU lock is transferred through
the policy. The v2 packaging pin remains unchanged until v3 is released.
