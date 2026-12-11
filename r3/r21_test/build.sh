#!/usr/bin/env bash
# R2 qualification only: build llama-cli, hash bytes, NEVER execute it.
set -euo pipefail
umask 022
export LC_ALL=C LANG=C TZ=UTC
CMAKE_BIN=$(command -v cmake)
NINJA_BIN=$(command -v ninja)
export PATH=/usr/bin:/bin
unset CFLAGS CXXFLAGS CPPFLAGS LDFLAGS CMAKE_PREFIX_PATH CMAKE_TOOLCHAIN_FILE CC CXX LD_PRELOAD LD_LIBRARY_PATH || true
export CC=/usr/bin/gcc-15 CXX=/usr/bin/g++-15
export CCACHE_DISABLE=1 GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0
root=/tmp/ofc-r2-deterministic-v1
source_commit=759d43c1ea14b12bcc18b1dc4405da3a8d46ed69
expected_image=20261129.15.1
fail() { printf 'R2_BLOCKED=%s\n' "$1"; exit 1; }
[[ "${GITHUB_REPOSITORY:-}" == js775315672-spec/Harness-Ouroboros-MCP ]] || fail REPOSITORY
[[ "${GITHUB_REF_NAME:-}" == exp/ofc-g044-r21-dependency-combined-r1 ]] || fail BRANCH
[[ "${GITHUB_RUN_ATTEMPT:-}" == 1 ]] || fail RETRY
[[ "${REPLICA:-}" == A || "${REPLICA:-}" == B ]] || fail REPLICA
[[ "${ImageVersion:-}" == "$expected_image" ]] || fail "IMAGE_VERSION_${ImageVersion:-MISSING}"
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 26.04 ]] || fail OS
[[ "$(uname -m)" == x86_64 ]] || fail ARCH
[[ "$($CC -dumpfullversion)" == 15.2.0 && "$($CXX -dumpfullversion)" == 15.2.0 ]] || fail GCC_VERSION
[[ "$("$CMAKE_BIN" --version | sed -n '1p')" == 'cmake version 4.5.1' ]] || fail CMAKE_VERSION
[[ "$("$NINJA_BIN" --version)" == 1.13.2 ]] || fail NINJA_VERSION
[[ ! -e "$root" ]] || fail BUILD_PATH_OCCUPIED
mkdir "$root"
# Keep fixed-path build only until ephemeral runner exits; no cache or artifacts.
export HOME="$root/home" TMPDIR="$root/tmp"
mkdir "$HOME" "$TMPDIR"
/usr/bin/git -c core.autocrlf=false -c core.filemode=true clone --depth 1 --branch b13141 https://github.com/ggml-org/llama.cpp.git "$root/src"
[[ "$(git -C "$root/src" rev-parse HEAD)" == "$source_commit" ]] || fail SOURCE_COMMIT
[[ -z "$(git -C "$root/src" status --porcelain)" ]] || fail DIRTY_SOURCE
export SOURCE_DATE_EPOCH="$(git -C "$root/src" show -s --format=%ct HEAD)"
[[ "$SOURCE_DATE_EPOCH" =~ ^[0-9]+$ ]] || fail SOURCE_EPOCH
source_tree=$(git -C "$root/src" rev-parse 'HEAD^{tree}')
# Normalize absolute paths and timestamps; fixed optimization target, no native CPU probes or caches.
flags="-march=x86-64 -mtune=generic -ffile-prefix-map=$root=/ofc-r2 -fdebug-prefix-map=$root=/ofc-r2 -fmacro-prefix-map=$root=/ofc-r2 -fno-record-gcc-switches"
args=(
  -G Ninja -DCMAKE_BUILD_TYPE=Release
  -DCMAKE_C_COMPILER=/usr/bin/gcc-15 -DCMAKE_CXX_COMPILER=/usr/bin/g++-15
  "-DCMAKE_MAKE_PROGRAM=$NINJA_BIN" -DCMAKE_AR=/usr/bin/ar -DCMAKE_RANLIB=/usr/bin/ranlib
  "-DCMAKE_C_FLAGS=$flags" "-DCMAKE_CXX_FLAGS=$flags"
  -DCMAKE_SKIP_RPATH=ON -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
  -DGGML_NATIVE=OFF -DGGML_CPU_ALL_VARIANTS=OFF -DGGML_BACKEND_DL=OFF
  -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON
  -DGGML_AVX_VNNI=OFF -DGGML_AVX512=OFF -DGGML_AVX512_VBMI=OFF -DGGML_AVX512_VNNI=OFF -DGGML_AVX512_BF16=OFF
  -DGGML_OPENMP=ON -DGGML_BLAS=OFF -DGGML_CCACHE=OFF -DGGML_LTO=OFF
  -DGGML_CUDA=OFF -DGGML_VULKAN=OFF -DGGML_SYCL=OFF -DGGML_HIP=OFF
  -DLLAMA_CURL=OFF -DBUILD_SHARED_LIBS=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF
  -DLLAMA_BUILD_UI=OFF -DLLAMA_BUILD_APP=OFF -DLLAMA_BUILD_SERVER=ON -DLLAMA_BUILD_TOOLS=ON
  -DLLAMA_BUILD_NUMBER=1 -DLLAMA_BUILD_COMMIT=759d43c1e
)
printf '%s\n' "${args[@]}" > "$root/build_args.txt"
args_sha=$(sha256sum "$root/build_args.txt" | cut -d' ' -f1)
# Digest observed tools and package inventory, not simply version labels.
for tool in "$CC" "$CXX" "$CMAKE_BIN" "$NINJA_BIN" /usr/bin/ld /usr/bin/as /usr/bin/ar /usr/bin/ranlib /usr/bin/git "$($CC -print-prog-name=cc1)" "$($CXX -print-prog-name=cc1plus)"; do
  sha256sum "$(realpath "$tool")"
done > "$root/tools.txt"
/usr/bin/dpkg-query -W -f='${Package}\t${Version}\t${Architecture}\n' | sort > "$root/packages.txt"
tools_sha=$(sha256sum "$root/tools.txt" | cut -d' ' -f1)
packages_sha=$(sha256sum "$root/packages.txt" | cut -d' ' -f1)
echo "R2_BUILD_INPUTS replica=$REPLICA image=$ImageVersion source=$source_commit source_tree=$source_tree source_epoch=$SOURCE_DATE_EPOCH args_sha256=$args_sha tools_sha256=$tools_sha packages_sha256=$packages_sha"
"$CMAKE_BIN" -S "$root/src" -B "$root/build" "${args[@]}"
# Reject unexpected native flags, and record actual effective command graph.
if grep -Eq -- '(^|[[:space:]])-m(arch|tune|cpu)=native([[:space:]]|$)' "$root/build/compile_commands.json"; then fail NATIVE_FLAGS; fi
commands_sha=$(sha256sum "$root/build/compile_commands.json" | cut -d' ' -f1)
if ! "$CMAKE_BIN" --build "$root/build" --target llama-cli -j 4 > "$root/build.log" 2>&1; then tail -n 80 "$root/build.log"; fail BUILD_FAILED; fi
tail -n 5 "$root/build.log"
bin="$root/build/bin/llama-cli"
[[ -f "$bin" && -x "$bin" ]] || fail BINARY_MISSING
/usr/bin/readelf -h "$bin" | grep -E 'Class:|Machine:|Type:'
/usr/bin/readelf -d "$bin" | grep -E 'NEEDED|RPATH|RUNPATH' || true
# Check actual linked libraries by name and content without invoking llama-cli or ldd.
# ldconfig cache is only consulted, no changes made.
/usr/bin/readelf -d "$bin" | sed -n 's/.*Shared library: \[\(.*\)\]/\1/p' | sort > "$root/needed.txt"
while IFS= read -r lib; do
  p=$(/sbin/ldconfig -p | awk -v l="$lib" '$1==l && /x86-64/ {if (!found) {print $NF; found=1}}')
  [[ -n "$p" && -f "$p" ]] || fail "DEPENDENCY_MISSING_$lib"
  printf '%s ' "$lib"; sha256sum "$p" | cut -d' ' -f1
done < "$root/needed.txt" > "$root/deps.txt"
deps_sha=$(sha256sum "$root/deps.txt" | cut -d' ' -f1)
binary_sha=$(sha256sum "$bin" | cut -d' ' -f1)
bytes=$(stat -c %s "$bin")
printf 'R2_REPLICA_RESULT {"replica":"%s","image":"%s","source_commit":"%s","source_tree":"%s","source_epoch":"%s","args_sha256":"%s","tools_sha256":"%s","packages_sha256":"%s","commands_sha256":"%s","deps_sha256":"%s","binary_sha256":"%s","binary_bytes":%s,"real_model_calls":0,"operational_approval_consumed":false,"binary_executed":false}\n' "$REPLICA" "$ImageVersion" "$source_commit" "$source_tree" "$SOURCE_DATE_EPOCH" "$args_sha" "$tools_sha" "$packages_sha" "$commands_sha" "$deps_sha" "$binary_sha" "$bytes"

# Preserve exact R2 compilation recipe; inspect observed inputs only after build.
/usr/bin/python3 -B "$GITHUB_WORKSPACE/r21_test/audit.py" "$root" "$NINJA_BIN" "$REPLICA"
