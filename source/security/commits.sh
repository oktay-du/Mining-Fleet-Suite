#!/usr/bin/env bash
set -euo pipefail
out=${1:?private report folder required}
jq -e '{queries: [.components[].purl | split("@")[1] | {commit:.}]} |
  if (.queries|length)>0 and all(.queries[].commit; test("^[0-9a-f]{40}$"))
  then . else error("invalid upstream commit") end' security/windows.cdx.json >"$out/queries.json"
curl --fail --silent --show-error --retry 2 --max-time 60 \
    -H 'Content-Type: application/json' --data-binary "@$out/queries.json" \
    https://api.osv.dev/v1/querybatch -o "$out/commits.json"
jq -e --slurpfile native security/windows.cdx.json '
  .results as $r | $native[0].components as $c |
  if ($r|length) != ($c|length) then error("incomplete response") else
  [range(0; $c|length) as $i | {name:$c[$i].name, version:$c[$i].version,
   findings:[$r[$i].vulns[]?.id], next:$r[$i].next_page_token}] end' "$out/commits.json" >"$out/native.json"
cat "$out/native.json"
jq -e 'all(.[]; (.findings|length) == 0 and (.next|not))' "$out/native.json"
