#!/usr/bin/env bash
# Build the upstream library and this project's STEP adapter under one prefix.
# No global installation. The encoder check never calls pio_open or touches GPIO.
set -euo pipefail
root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$root"
prefix="$root/build/pi5"
mkdir -p "$prefix"
rev=f35f8bb97d39ed91d1f8adf5a2d5ab1ed50ecd3c
sha=7a98e6996214aab795e3c9fc20d5a3652baaebcb137b55c9055ecf7d35adba34
archive="$prefix/utils-$rev.tar.gz"
if [ ! -f "$archive" ]; then
  curl -fLSs --retry 3 -o "$archive.part" "https://codeload.github.com/raspberrypi/utils/tar.gz/$rev"
  mv -- "$archive.part" "$archive"
fi
printf '%s  %s\n' "$sha" "$archive" | sha256sum -c -
tar -xzf "$archive" -C "$prefix" "utils-$rev/piolib"
src="$prefix/utils-$rev/piolib"
cc -O2 -fPIC -shared -DLIBRARY_BUILD=1 -I"$src/include" \
  "$src"/{piolib,library_piochips,pio_rp1}.c -o "$prefix/libpio.so" -pthread -Wl,-z,defs
cc -O2 -Wall -Wextra -fPIC -shared -I"$src/include" native/step.c \
  -o "$prefix/libfurpio.so" -L"$prefix" -lpio -pthread -Wl,-z,defs -Wl,-rpath,'$ORIGIN'
cc -O2 -I"$src/include" native/encode_test.c -o "$prefix/check-code" \
  -L"$prefix" -lfurpio -lpio -pthread -Wl,-rpath,'$ORIGIN'
"$prefix/check-code" | diff -u native/step-10us.txt -
echo "RP1 instruction check passed. No hardware opened."
cc -O2 -Wall -Wextra -I"$src/include" native/transport_test.c native/step.c \
  -o "$prefix/check-transport" -L"$prefix" -lpio -pthread -Wl,-rpath,'$ORIGIN' \
  -Wl,--wrap=open,--wrap=close,--wrap=ioctl
"$prefix/check-transport"
