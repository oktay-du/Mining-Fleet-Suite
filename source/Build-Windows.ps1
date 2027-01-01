param([switch]$PrepareOnly, [string]$BuildPython)
$ErrorActionPreference = "Stop"
$saved = @{}
foreach ($key in 'PYTHON_JIT','PYTHON_GIL','PYTHONHOME','PYTHONPATH') {
    $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
}
Push-Location $PSScriptRoot
try {
    if ((Get-PSDrive -Name $PSScriptRoot.Substring(0,1)).Free -lt 1GB) { throw 'Not enough disk space' }
    if (!$BuildPython) { throw 'Supply -BuildPython with a verified cp314 build venv.' }
    $python = (Get-Item -LiteralPath $BuildPython).FullName
    $env:PYTHON_JIT = '1'
    $env:PYTHON_GIL = '1'
    $env:PYTHONHOME = $null
    $env:PYTHONPATH = $null
    & $python -s -B check_build314.py
    if ($LASTEXITCODE -ne 0) { throw 'Invalid build runtime' }
    [void][IO.Directory]::CreateDirectory((Join-Path $PSScriptRoot 'build'))
    & x86_64-w64-mingw32-gcc -Wall -Wextra -Werror -O2 -flto -s -municode -static-libgcc '-Wl,--dynamicbase,--high-entropy-va,--nxcompat,--no-insert-timestamp' desktop_win.c -o build/desktop-host.exe
    if ($LASTEXITCODE -ne 0) { throw 'Desktop host build failed' }
    & $python -s -B build_notices.py desktop
    if ($LASTEXITCODE -ne 0) { throw "Build failed" }
    if ($PrepareOnly) { return }
    $result = Start-Process -FilePath "$PSScriptRoot\dist\MiningFleet\MiningFleet.exe" -ArgumentList "--check-ui" -PassThru -WindowStyle Hidden -Wait
    if ($result.ExitCode -ne 0) { throw "UI test failed" }
    Write-Output "UI OK"
} finally {
    Pop-Location
    foreach ($key in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($key, $saved[$key], 'Process')
    }
}
