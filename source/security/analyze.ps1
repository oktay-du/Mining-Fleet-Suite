$ErrorActionPreference = 'Stop'
Import-Module PSScriptAnalyzer -RequiredVersion 1.24.0
$hits = @(Get-ChildItem -Path . -Recurse -File -Include *.ps1,*.psm1,*.psd1 |
    ForEach-Object { Invoke-ScriptAnalyzer -Path $_.FullName })
$hits | Select-Object ScriptName,Line,RuleName,Severity | ConvertTo-Json
if ($hits.Count) { exit 1 }
