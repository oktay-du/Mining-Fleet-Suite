#!/usr/bin/env bash
# Offline Windows runtime build. Run from a new directory containing only the five pinned inputs.
set -euo pipefail
umask 077
security=$(cd -- "$(dirname -- "$0")" && pwd)
root=$PWD
sha256sum --check --strict <<'SUMS'
3cc72b5a42e613a1927f9fcf8c595760164fb488ec86db37bda4d6c6f0e75d6e  python-3.14.11-amd64.zip
96938a47f6222dcfcd9e0777fd78e64e9299209557c219d83693c4eeaba29247  03cc8bb1ea4d62d069124cebba437e2c7145021c.patch
75f7a4d7b17af8218d87c259b81777e0472d985f551d38d68863ff019c62cd7a  e71fc0b3e4b3c65630396a0dab7ca347ccb6ef62.patch
05eb2f5615503e72939a7224d68b4aff572c6b0438ee4a17d0a4b481f399362d  pyinstaller-6.22.3.tar.gz
02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584  zlib-1.4.tar.gz
SUMS
mkdir python boot
unzip -q python-3.14.11-amd64.zip -d python
(
    cd python
    sed -i 's/\r$//' Lib/http/client.py Lib/ssl.py
    for f in ../*.patch; do
        git apply --include='Lib/http/client.py' --include='Lib/ssl.py' "$f"
    done
    jq -r 'to_entries[] | .value+"  "+.key' "$security/python314.json" | sha256sum --check --strict
)
tar -xzf pyinstaller-6.22.3.tar.gz -C boot --strip-components=2 pyinstaller-6.22.3/bootloader
tar -xzf zlib-1.4.tar.gz -C boot
cd boot
patch -p1 --fuzz=0 <"$security/pyinstaller-6.22.3-fleet.patch"
mkdir obj
flags=(-O2 -flto -mcrtdll=ucrt -mms-bitfields -municode -DWIN32 -DHAVE_STDBOOL_H -DHAVE_WCSDUP
    -D_WIN32_WINNT=0x0a00 -DNTDDI_VERSION=0x0a000000 -D_CRT_SECURE_NO_WARNINGS -Isrc -Izlib-1.4)
for source in src/*.c zlib-1.4/{adler32,crc32,inffast,inflate,inftrees,zutil}.c; do
    x86_64-w64-mingw32-gcc "${flags[@]}" -c "$source" -o "obj/$(basename "$source").o"
done
x86_64-w64-mingw32-gcc "${flags[@]}" -s -static-libgcc \
    -Wl,--dynamicbase,--high-entropy-va,--nxcompat,--no-insert-timestamp,--stack,2000000 \
    obj/*.o -luser32 -lcomctl32 -lkernel32 -ladvapi32 -lgdi32 -lole32 -o "$root/fleet-run.exe"
cd "$root"
echo "$(cat "$security/bootloader.sha256")  fleet-run.exe" | sha256sum --check --strict
