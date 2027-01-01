#Requires -Version 7.2
[CmdletBinding()]
param([switch]$PrepareOnly, [switch]$CheckEngine, [Parameter(Mandatory)][string]$BuildPython)
$ErrorActionPreference = 'Stop'
$python = (Get-Item -LiteralPath $BuildPython).FullName
Push-Location $PSScriptRoot
try {
    if ($CheckEngine) {
        & $python -I -B packaging/sharedsetup.py --check
        if ($LASTEXITCODE -ne 0) { throw 'SharedSetup version check failed' }
        return
    }
    & ./Build-Windows.ps1 -PrepareOnly:$PrepareOnly -BuildPython $python
    & $python -I -B packaging/sharedsetup.py
    if ($LASTEXITCODE -ne 0) { throw 'SharedSetup packaging failed' }
} finally {
    Pop-Location
}
