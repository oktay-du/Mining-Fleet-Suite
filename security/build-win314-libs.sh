#!/usr/bin/env bash
# Run offline in a new directory containing only the four public inputs.
set -euo pipefail
umask 077
sha256sum -c --strict <<'SUMS'
809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03  openssl-3.5.10.tar.gz
2c2a48ed62307c0bddde95ee08f51b8becbd80cf54f42a602cc11a90a202bc7c  7b8b76968ed09e0d9b9e4a920f269c4b639953f9.patch
507437f7344d6bcf6b4255c9e8d16f4799b0e75f205561f2881d042990d016ae  efa1372d949a1ceb61063aa4cd9fb89caeca1257.patch
02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584  zlib-1.4.tar.gz
SUMS
mkdir output
export S=$PWD/output
tar -xzf openssl-3.5.10.tar.gz -C output
tar -xzf zlib-1.4.tar.gz -C output
cd output/openssl-3.5.10
patch -p1 --fuzz=0 <../../7b8b76968ed09e0d9b9e4a920f269c4b639953f9.patch
sed -n '/^diff --git a\/ssl\/ssl_local.h /,$p' ../../efa1372d949a1ceb61063aa4cd9fb89caeca1257.patch | patch -p1 --fuzz=0
while read -r expected file; do
    [[ $(git hash-object "$file") == "$expected" ]] || exit 1
done <<'OBJECTS'
a5c2474c2f8e34db1b999c7306c37e74701ab2ef crypto/x509/v3_addr.c
e710184737309b29fd9e77e3de07d7dd7164364b crypto/x509/v3_asid.c
2b477b2d09ed3292c32bef2c004099388fd9a96d ssl/ssl_local.h
5d67888de86b41bf4d5bcfd7e920b34868b6d1ee ssl/statem/statem_dtls.c
4bb2d6d9a6f845c92182dde7c30503810fc91832 test/build.info
575c38d578050bc4b9928deb33fbdb0d8d7e86e2 test/dtlstest.c
OBJECTS
# The official CPython x64 PE imports use unsuffixed OpenSSL names.
export SOURCE_DATE_EPOCH=1796688000
sed -i 's/"-x64"/""/' Configurations/platform/mingw.pm
perl Configure mingw64 shared no-legacy no-module --cross-compile-prefix=x86_64-w64-mingw32- --prefix='C:/Program Files/OpenSSL' --openssldir='C:/Program Files/Common Files/SSL' -O2 -static-libgcc -Wl,--nxcompat,--dynamicbase,--high-entropy-va,--no-insert-timestamp "-ffile-prefix-map=$S=."
make -j3 build_libs
make -j3 test/dtlstest.exe test/v3nametest.exe test/verify_extra_test.exe test/sslapitest.exe apps/openssl.exe
cd ../zlib-1.4
make -f win32/Makefile.gcc -j2 PREFIX=x86_64-w64-mingw32- SHARED_MODE=1 LOC='-static-libgcc -Wl,--nxcompat,--dynamicbase,--high-entropy-va,--no-insert-timestamp' zlib1.dll example_d.exe
cd ..
sha256sum openssl-3.5.10/lib{crypto,ssl}-3.dll zlib-1.4/zlib1.dll
