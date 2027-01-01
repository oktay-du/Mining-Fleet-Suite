#!/usr/bin/env bash
# Install in a fresh Ubuntu x64 Actions runner. No sudo or global pip.
set -euo pipefail
umask 077
cd "$(dirname -- "$0")"
dest=$(mktemp -d "${RUNNER_TEMP:?}/fleet-tools.XXXXXXXX")
echo "$dest" >>"${GITHUB_PATH:?}"
while read -r name _version hash url; do
    [[ "$name" =~ ^[a-z-]+$ && "$url" == https://github.com/*/releases/download/* ]]
    curl --proto '=https' --proto-redir '=https' --fail --location --retry 3 --max-time 240 --silent --show-error "$url" -o "$dest/download"
    printf '%s  %s\n' "${hash#sha256:}" "$dest/download" | sha256sum --check --strict
    if [[ $url == *.tar.gz ]]; then
        tar -xzOf "$dest/download" "$name" > "$dest/$name"
    else
        cp "$dest/download" "$dest/$name"
    fi
    chmod 700 "$dest/$name"
done <tools.lock
for package in bandit==1.9.4 semgrep==1.190.0 pip-audit==2.10.1 zizmor==1.33.1 checkov==3.4.20 shellcheck-py==0.12.0.1; do
    tool="$dest/${package%%==*}-env"
    python -m venv "$tool"
    "$tool/bin/python" -m pip install --disable-pip-version-check "$package"
    echo "$tool/bin" >>"$GITHUB_PATH"
done
dotnet tool install --tool-path "$dest" Microsoft.CST.DevSkim.CLI --version 1.0.103
pwsh -NoProfile -NonInteractive -Command 'Install-Module PSScriptAnalyzer -RequiredVersion 1.24.0 -Scope CurrentUser -Repository PSGallery -Force -ErrorAction Stop'
if [[ -n $(find ../ -type f -name Cargo.toml -print -quit) ]]; then
    rustup component add clippy
    cargo install --locked cargo-audit cargo-deny
fi
