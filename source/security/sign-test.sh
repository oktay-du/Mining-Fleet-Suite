#!/usr/bin/env bash
# Disposable offline test only. No public transparency-log submission.
set -euo pipefail
umask 077
file=$(realpath -- "${1:?Pass a local file}")
test -s "$file"
dir=$(mktemp -d)
trap 'rm -f -- "$dir/cosign.key" "$dir/cosign.pub" "$dir/test.sig" "$dir/invalid"; rmdir "$dir"' EXIT
cd "$dir"
COSIGN_PASSWORD=$(openssl rand -hex 32)
export COSIGN_PASSWORD
cosign generate-key-pair
cosign sign-blob --key cosign.key --use-signing-config=false --tlog-upload=false --bundle test.sig "$file"
verify=(cosign verify-blob --offline --key cosign.pub --rekor-threshold=0 --bundle test.sig)
"${verify[@]}" "$file"
printf 'different file\n' >invalid
if "${verify[@]}" invalid; then
    echo 'Negative signature test failed.' >&2
    exit 1
fi
echo 'Signature accepted, different file rejected.'
