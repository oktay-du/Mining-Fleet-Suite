# Windows x64 · CPython 3.14.11 · private validation build

Use a trusted, empty build directory and an isolated Windows x64 test account.
The reference distribution is the regular Python.org 3.14.11 amd64 ZIP, GIL enabled.
The 20261215 Astral Windows build failed the JIT availability check.
Do not copy any cp313 modules or change a system or shared Python installation.

1. Prepare the interpreter and bootloader in a fresh Linux scratch directory. Place these five
   public inputs next to each other and run `bash <Source>/security/prepare-fleet-runtime.sh`.
   Requires MinGW-w64 GCC 14 with UCRT, git outside a worktree, patch, unzip, tar, jq and coreutils.
   The script validates hashes and builds a fresh `python` directory plus `fleet-run.exe`.

   - [python-3.14.11-amd64.zip](https://www.python.org/ftp/python/3.14.11/python-3.14.11-amd64.zip)
   - [03cc8bb1ea4d62d069124cebba437e2c7145021c.patch](https://github.com/python/cpython/commit/03cc8bb1ea4d62d069124cebba437e2c7145021c.patch)
   - [e71fc0b3e4b3c65630396a0dab7ca347ccb6ef62.patch](https://github.com/python/cpython/commit/e71fc0b3e4b3c65630396a0dab7ca347ccb6ef62.patch)
   - [pyinstaller-6.22.3.tar.gz](https://files.pythonhosted.org/packages/63/41/f90302845945abd4ed647933ff5ee7c6ac93983187be67f897b6cb613331/pyinstaller-6.22.3.tar.gz)
   - [zlib-1.4.tar.gz](https://github.com/madler/zlib/releases/download/v1.4/zlib-1.4.tar.gz)

   Copy the verified bootloader to `Source/build/fleet-run.exe`. Do not overwrite a shared
   bootloader or interpreter. CPython and PyInstaller license terms still apply to changes.
2. From an isolated Linux build directory, run the included
   `security/build-win314-libs.sh` with MinGW-w64 GCC 14, binutils, git, make, patch and Perl.
   The four public inputs and hashes are listed at the top of that script.
   Use the OpenSSL 3.5.10 tarball and the two upstream commit patches
   (add `.patch` to the commit URLs in `security/windows.cdx.json`) and the
   [zlib 1.4 tarball](https://github.com/madler/zlib/releases/download/v1.4/zlib-1.4.tar.gz).
   Copy only the rebuilt libcrypto-3.dll, libssl-3.dll and zlib1.dll to DLLs in the disposable PSF copy.
   Verify all three against `security/runtime.json`. Never update a pin to suppress an error.
   The compiler, paths and build metadata can affect binary hashes. Review deviations independently.
3. Provide a trusted x86_64-w64-mingw32-gcc toolchain in the build process only.
   Run these commands from Source in a private PowerShell test process with no inherited Python overrides.
   Replace bracketed values with the verified local paths. The wheel directory contains the seven files in the lock.
   The environment must be new and outside the source tree.

~~~powershell
$base = '<isolated-python>\python.exe'
$build = '<empty-venv>'
$env:PYTHON_JIT = '1'
$env:PYTHON_GIL = '1'
& $base -m venv --without-pip $build
& $base -m pip --python $build install --no-index --find-links '<wheel-directory>' --only-binary=:all: --require-hashes -r requirements-win314.lock
& $base -m pip --python $build check
$py = Join-Path $build 'Scripts\python.exe'
& $py -s -B check_build314.py
& $py -s -B -m unittest -v
.\Build-LegacyUpdater.ps1 -BuildPython $py -PrepareOnly
.\dist\MiningFleet\MiningFleet.exe --runtime-info
.\dist\MiningFleet\MiningFleet.exe --check-ui
.\dist\MiningFleet\MiningFleet.exe --cli schema ui-navigate
.\dist\MiningFleet-0.1.2-x64.exe --runtime-info
.\dist\MiningFleet-0.1.2-x64.exe --self-test
~~~

Stop on any failure. Use only disposable profiles and never enable FLEET_SMOKE for these checks.
PrepareOnly skips the desktop UI probe. SharedSetup still runs in packaging mode.
The preceding legacy-updater checks apply to Build-LegacyUpdater.ps1.

## Sharing and startup

`check_build314.py --shared` compares the explicitly selected interpreter and its entire installed
distribution map to a candidate record under `%LOCALAPPDATA%\App-Verbund\SharedSetup\inventory.json`.
The test contract is an `environments` array with `executable` and `packages` (normalized name to exact
version). Confirm the actual shared schema before use. Inventory entries are never executed.
Use a verified disposable copy. A match alone does not authenticate package bytes.
A missing catalog, changed package or duplicate record must never authorize reuse.

The desktop host uses the CPython 3.14 initialization API, process-local JIT settings, and only the
bundled base_library.zip, stdlib.zip and _internal. It rejects Python startup overrides, does not load
site or user packages and uses no shell for arguments. PyInstaller still collects the dependencies.
The one-file bootloader has a reviewed local patch for CPython 3.14. It sanitizes Python startup
variables before loading the DLL, explicitly sets safe paths, disables site and keeps PyInstaller's
fixed import roots. It uses a GUID suffix to preserve the full PID in the temporary directory name.
The directory security descriptor and parent process checks remain intact. Check both binaries with
`--runtime-info` including `siteDisabled`, `safePath`, `internalPathsOnly` and `expatAvailable`.
The upstream version scanner still identifies the two CPython advisories by base revision. Verify
the backports independently against `security/python314.json`.
`MINING_FLEET_JIT=0` disables the JIT for a diagnostic process. Remove that override after
comparison. Windows source shortcuts select regular Python 3.14 through the installed Python launcher.
The source test equivalent is `python -P -s -S -B start314.py --cli commands` with PYTHON_JIT=1.
The separate Linux binary, remote hosts, system helpers and security tool environments are outside
this Windows build. No Torch, CUDA, model server, miner or driver is needed to start the app.
