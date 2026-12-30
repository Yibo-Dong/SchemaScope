#!/usr/bin/env bash
set -euo pipefail
WORK="${1:?work dir}"; VARIANT="${2:-original}"
HERE="$(cd "$(dirname "$0")" && pwd)"; SOURCE="$(dirname "$HERE")"
JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@25/libexec/openjdk.jdk/Contents/Home}"
Z3_PREFIX="${Z3_PREFIX:-/opt/homebrew/opt/z3}"
export JAVA_HOME RUSTC_BOOTSTRAP=1
export Z3_SYS_Z3_HEADER="$Z3_PREFIX/include/z3.h" BINDGEN_EXTRA_CLANG_ARGS="-I$Z3_PREFIX/include" LIBRARY_PATH="$Z3_PREFIX/lib"

case "$VARIANT" in
  original|fixed) ;;
  *) echo "Expected original or fixed" >&2; exit 2 ;;
esac
mkdir -p "$WORK"
cd "$(mktemp -d "$WORK/qed-$VARIANT.XXXXXX")"
git clone https://github.com/qed-solver/parser.git parser
git clone https://github.com/qed-solver/prover.git prover
git -C parser checkout -q 684daf23e5c2595726d3411ff3dc04b1c38a4409
git -C prover checkout -q 31f4b6c
sed -i.bak -e 's#<source>19</source>#<source>25</source>#' -e 's#<target>19</target>#<target>25</target>#' parser/pom.xml
(cd parser && mvn -q -DskipTests package)
if [ "$VARIANT" = fixed ]; then
  for p in "$SOURCE"/bugs/patches/*qed*.patch; do (cd prover && patch -p1 -s < "$p"); done
fi
(cd prover && cargo build --release)

DEST="$SOURCE/checkers/qed"
if [ "$VARIANT" = fixed ]; then DEST="$DEST-fixed"; fi
mkdir -p "$DEST/parser/target" "$DEST/prover/target/release"
cp parser/target/qed-parser-1.0-SNAPSHOT-jar-with-dependencies.jar "$DEST/parser/target/"
cp prover/target/release/qed-prover "$DEST/prover/target/release/"
echo "installed QED ($VARIANT) into $DEST"
