#!/usr/bin/env bash
# Run from a clean checkout. Reports stay outside the checkout.
set -euo pipefail
umask 077
cd "$(dirname -- "$0")/.."
out=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/fleet-checks.XXXXXXXX")
echo "Reports: $out"
export SYFT_CHECK_FOR_APP_UPDATE=false GRYPE_CHECK_FOR_APP_UPDATE=false
export CHECKOV_DISABLE_VERSION_CHECK=true SEMGREP_SEND_METRICS=off
export TRIVY_DISABLE_TELEMETRY=true DOTNET_CLI_TELEMETRY_OPTOUT=1 POWERSHELL_TELEMETRY_OPTOUT=1
failed=0
report() {
    echo "$*" | tee -a "$out/status.txt"
}
run() {
    local title=$1 rc=0
    shift
    "$@" >"$out/$title.log" 2>"$out/$title.err" || rc=$?
    if ((rc)); then
        report "$title - review required (exit $rc)"
        failed=1
    else
        report "$title - completed (exit 0)"
    fi
}
run Bandit bandit -r . -f json -q
run Bearer bearer scan . --disable-version-check --disable-domain-resolution --no-extract --format json --exit-code 1
run Semgrep semgrep scan --metrics off --disable-version-check --config p/python --config p/security-audit --json --error .
run DevSkim devskim analyze -I . -O "$out/devskim.sarif" --skip-excerpts
run DevSkim-results jq -e '[.runs[].results[]] | length == 0' "$out/devskim.sarif"
run Trivy trivy fs --scanners vuln,secret,misconfig --exit-code 1 --format json .
run OSV osv-scanner scan source --all-packages -f json -L requirements.txt -L security/windows.cdx.json
run OSV-inventory jq -e --slurpfile native security/windows.cdx.json -f security/inventory.jq "$out/OSV.log"
# GitHub PURLs are classified as Actions by OSV-Scanner. Also query the public release commits.
run OSV-commits bash security/commits.sh "$out"
run Gitleaks gitleaks dir --redact --no-banner --report-format json --report-path "$out/leaks.json" .
run pip-audit pip-audit -r requirements.txt --no-deps --disable-pip --format json
run PSScriptAnalyzer pwsh -NoProfile -NonInteractive -File security/analyze.ps1
mapfile -d '' scripts < <(find . -type f -name '*.sh' -print0)
run ShellCheck shellcheck "${scripts[@]}"
run Zizmor zizmor --persona auditor --offline .github/workflows
run Actionlint actionlint .github/workflows/*.yml
run Checkov checkov -d . --output json
mapfile -d '' docker < <(find . -type f \( -iname 'Dockerfile*' -o -iname '*.dockerfile' \) -print0)
if ((${#docker[@]})); then run Hadolint hadolint "${docker[@]}"; else report 'Hadolint - no Dockerfile'; fi
mapfile -d '' rust < <(find . -type f -name Cargo.toml -print0)
if ((${#rust[@]})); then
    for i in "${!rust[@]}"; do
        manifest=${rust[i]}
        run "Cargo-Audit-$i" cargo audit --file "$(dirname "$manifest")/Cargo.lock"
        run "Cargo-Deny-$i" cargo deny --manifest-path "$manifest" check
        run "Clippy-$i" cargo clippy --manifest-path "$manifest" --locked --all-targets -- -D warnings
    done
else
    report 'Cargo Audit, Cargo Deny, Rust Clippy - no Cargo.toml'
fi
run Syft syft scan dir:. -o "cyclonedx-json=$out/source.cdx.json"
run Syft-inventory jq -e '.components | length > 0' "$out/source.cdx.json"
run Grype grype "sbom:$out/source.cdx.json" -o json --fail-on low
run Grype-Windows grype sbom:security/windows.cdx.json -o json --fail-on low
run Scorecard scorecard --local=. --format=json
run Cosign bash security/sign-test.sh "$out/source.cdx.json"
counts() {
    local number
    number=$(jq -er "$2" "$out/$3") || { failed=1; report "$1 - result unreadable"; return; }
    [[ $number =~ ^[0-9]+([.][0-9]+)?$ ]] || { failed=1; report "$1 - invalid count"; return; }
    report "$1 $number"
}
counts 'Bandit issues' '.results|length' Bandit.log
counts 'Semgrep issues' '.results|length' Semgrep.log
counts 'DevSkim issues' '[.runs[].results[]]|length' devskim.sarif
counts 'OSV packages' '[.results[].packages[]]|length' OSV.log
counts 'OSV upstream matches' '[.[].findings[]]|length' native.json
counts 'Grype source matches' '.matches|length' Grype.log
counts 'Grype Windows matches' '.matches|length' Grype-Windows.log
counts 'Scorecard local score' '.score' Scorecard.log
report 'CodeQL - disabled by project policy'
if [[ -n ${GITHUB_STEP_SUMMARY:-} ]]; then
    sed 's/^/- /' "$out/status.txt" >>"$GITHUB_STEP_SUMMARY"
fi
exit "$failed"
