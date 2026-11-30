#!/bin/sh
set -eu
case "${ASAN_BUILD_JOBS:-2}" in ''|*[!0-9]*|0) echo 'Invalid build parallelism' >&2; exit 1;; esac
flags='-fsanitize=address -fno-omit-frame-pointer -fno-pie'
link_flags='-fsanitize=address -no-pie'
mkdir -p /build/dolphin
cat > /build/dolphin/arguments.txt <<'ARGS'
-DCMAKE_BUILD_TYPE=RelWithDebInfo
-DCMAKE_INSTALL_BINDIR=/usr/games
-DCMAKE_INSTALL_DATADIR=/usr/share/games
-DDISTRIBUTOR=animaltown-validation-asan
-DUSE_DISCORD_PRESENCE=OFF
-DUSE_MGBA=OFF
-DUSE_RETRO_ACHIEVEMENTS=OFF
-DUSE_SYSTEM_LIBS=ON
-DUSE_SYSTEM_MBEDTLS=OFF
-DENABLE_TESTS=OFF
-DENABLE_QT=OFF
-DENABLE_NOGUI=ON
-DENABLE_HEADLESS=OFF
-DENABLE_LTO=OFF
-DENCODE_FRAMEDUMPS=ON
-DDOLPHIN_WC_BRANCH=master
-DDOLPHIN_WC_DESCRIBE=2609b-asan
-DDOLPHIN_WC_REVISION=3a5b3743b18da3e8f04cbc44f20dc50fbd3a9ef3
ARGS
set --
while IFS= read -r option; do set -- "$@" "$option"; done < /build/dolphin/arguments.txt
cmake -S /src/dolphin -B /build/dolphin -G Ninja "$@" \
    "-DCMAKE_C_FLAGS=$flags" "-DCMAKE_CXX_FLAGS=$flags" \
    "-DCMAKE_EXE_LINKER_FLAGS=$link_flags"
cmake --build /build/dolphin --target dolphin-emu-nogui --parallel "${ASAN_BUILD_JOBS:-2}"
mkdir -p /stage/usr/games /stage/usr/local/share/animaltown
cp /build/dolphin/Binaries/dolphin-emu-nogui /stage/usr/games/dolphin-emu-nogui
objcopy --only-keep-debug /stage/usr/games/dolphin-emu-nogui /build/dolphin/dolphin-emu-nogui.debug
strip --strip-debug /stage/usr/games/dolphin-emu-nogui
objcopy --add-gnu-debuglink=/build/dolphin/dolphin-emu-nogui.debug /stage/usr/games/dolphin-emu-nogui
ANIMALTOWN_ASAN_C_FLAGS="$flags" ANIMALTOWN_ASAN_LINK_FLAGS="$link_flags" \
    python3 /opt/asan-image/record-dolphin-asan.py
