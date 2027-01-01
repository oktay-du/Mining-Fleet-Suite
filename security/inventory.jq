[.results[] | select(.source.path | endswith("windows.cdx.json")) | .packages[].package.purl] as $scanned |
    ($native[0].components | length > 0) and
    ([$native[0].components[].purl] - $scanned == []) and
    any(.results[]; (.source.path | endswith("requirements.txt")) and (.packages|length > 0))
