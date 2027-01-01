param([switch]$PrepareOnly, [string]$BuildPython)
$ErrorActionPreference = 'Stop'
$saved = @{}
foreach ($key in 'PYTHON_JIT','PYTHON_GIL','PYTHONHOME','PYTHONPATH') {
    $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
}
Push-Location $PSScriptRoot
try {
    if (!$BuildPython) { throw 'Supply -BuildPython with a verified cp314 build venv.' }
    $python = (Get-Item -LiteralPath $BuildPython).FullName
    $env:PYTHON_JIT = '1'
    $env:PYTHON_GIL = '1'
    $env:PYTHONHOME = $null
    $env:PYTHONPATH = $null
    & $python -s -B check_build314.py
    if ($LASTEXITCODE -ne 0) { throw 'Invalid build runtime' }
    if ([Environment]::Is64BitOperatingSystem -eq $false -or (& $python -s -B -c "import platform;print(platform.machine())") -ne "AMD64") { throw 'Windows x64 required' }
    if ((Get-PSDrive -Name $PSScriptRoot.Substring(0,1)).Free -lt 1GB) { throw 'Not enough disk space' }
    & .\Build-Windows.ps1 -PrepareOnly:$PrepareOnly -BuildPython $BuildPython
    $name = & $python -s -B -c "import matrix_updater as u,suite_link as s;u.require(s.VERSION==u.VERSION,'Version mismatch');print(s.windows_release_name(u.VERSION))"
    if ($LASTEXITCODE -ne 0) { throw 'Version mismatch' }
    & $python -s -B -c "import matrix_updater as u; u.pack(u.Path('dist/MiningFleet'),u.Path('build/fleet-package.zip'))"
    if ($LASTEXITCODE -ne 0) { throw 'Package failed' }
    & $python -s -B build_notices.py updater
    if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
    $file = Join-Path $PSScriptRoot "dist\$name.exe"
    if (!$PrepareOnly) {
        foreach ($program in @($file, (Join-Path $PSScriptRoot "dist\MiningFleet\MiningFleet.exe"))) {
            $report = (& $program --runtime-info | ConvertFrom-Json)
            if ($LASTEXITCODE -ne 0 -or $report.version -ne '3.14.11' -or $report.bits -ne 64 -or
                !$report.gil -or !$report.jitAvailable -or !$report.jitEnabled -or
                !$report.safePath -or !$report.siteDisabled -or !$report.internalPathsOnly -or
                $false -ne $report.expatAvailable) { throw 'Embedded runtime verification failed' }
        }
        & $file --self-test
        if ($LASTEXITCODE -ne 0) { throw 'Self-test failed' }
    }
    (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() + "  $name.exe" | Set-Content -Encoding ascii -LiteralPath "$file.sha256"
    if (!$PrepareOnly) {
        if ($name -cnotmatch '^MiningFleet-([0-9]+\.[0-9]+\.[0-9]+)-x64$') {
            throw 'Unexpected release filename'
        }
        $base = Join-Path $PSScriptRoot 'Release'
        $target = Join-Path $base ('v' + $Matches[1])
        [void][IO.Directory]::CreateDirectory($base)
        if (((Get-Item -LiteralPath $base).Attributes -band [IO.FileAttributes]::ReparsePoint) -or (Test-Path -LiteralPath $target)) {
            throw 'Unsafe release folder or release already exists. Keep the existing release intact.'
        }
        $stage = Join-Path $base ([guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($stage)
        $copy = Join-Path $stage "$name.exe"
        [IO.File]::Copy($file, $copy, $false)
        $hash = (Get-FileHash -LiteralPath $copy -Algorithm SHA256).Hash.ToLowerInvariant()
        if ((Get-Content -LiteralPath "$file.sha256") -cne "$hash  $name.exe") { throw 'Release hash mismatch' }
        [IO.File]::Copy("$file.sha256", "$copy.sha256", $false)
        [IO.Directory]::Move($stage, $target)
        Write-Output "Offline installer and updater in $target"
    }
} finally {
    Pop-Location
    foreach ($key in $saved.Keys) {
        [Environment]::SetEnvironmentVariable($key, $saved[$key], 'Process')
    }
}
