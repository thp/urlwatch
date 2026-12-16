#!/bin/sh
# Update man pages from source
# 2022-03-15 Thomas Perl

VERSION=$(python3 -m hatchling version)

if [ "$VERSION" = "" ]; then
    echo "Failed to determine version via Hatchling"
    exit 1
fi

set -e

make -C docs clean man
cp -rpv docs/build/man/man? share/man/

for filename in share/man/man?/*.?; do
    sed -i '' -e 's/.TH "\(URLWATCH[^"]*\)" "\([0-9]*\)" "\([^"]*\)" "" "\([^"]*\)"/.TH "\1" "\2" "\3" "urlwatch '"$VERSION"'" "urlwatch '"$VERSION"' Documentation"/g' "$filename"
    diff -u "docs/build/${filename#share/}" "$filename" || true
done
