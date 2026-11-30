#!/bin/sh
set -eu
mkdir -p /src/archives
cd /src/archives
origin="https://snapshot.debian.org/archive/debian/${ANIMALTOWN_DEBIAN_SNAPSHOT}/pool/main/d/dolphin-emu"
for name in dolphin-emu_2609.b+dfsg-1.dsc dolphin-emu_2609.b+dfsg.orig.tar.xz dolphin-emu_2609.b+dfsg-1.debian.tar.xz; do
    curl --fail --show-error --location --retry 3 --connect-timeout 20 --max-time 900 \
        "$origin/$name" --output "$name"
done
sha256sum --check <<'SUMS'
f814ca630589a07a3f6963d4c13475c9566fecbe8a77234c63798b9651239a24  dolphin-emu_2609.b+dfsg-1.dsc
00563a4bd30910fb30442c4a016845e53304490aab1055a1aa27aa0c5486723c  dolphin-emu_2609.b+dfsg.orig.tar.xz
98ed3f424d9072e83a165c4529e24eb8c600229bf38f23326795fddd863eea18  dolphin-emu_2609.b+dfsg-1.debian.tar.xz
SUMS
dpkg-source -x dolphin-emu_2609.b+dfsg-1.dsc /src/dolphin
