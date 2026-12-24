#!/bin/bash
# Run only inside a fresh Ubuntu Noble amd64 build image.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
[[ $(dpkg --print-architecture) == amd64 ]]
cd /opt/langbench
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Use the mirror while pinned releases are still available, then the dated archive.
echo 'Installing package transport'
apt_opts=(-o Acquire::Retries=3 -o Acquire::Languages=none -o APT::Update::Error-Mode=any)
apt-get "${apt_opts[@]}" update -qq
apt-get "${apt_opts[@]}" install -y -qq --no-install-recommends ca-certificates curl xz-utils

fetch() {
    local url=$1 digest=$2 dest=$3
    echo "Fetching ${dest##*/}"
    curl -fsSL --retry 4 --connect-timeout 25 --max-time 360 --proto '=https' "$url" -o "$dest"
    printf '%s  %s\n' "$digest" "$dest" | sha256sum -c -
}
fetch https://apt.llvm.org/llvm-snapshot.gpg.key \
    8b2a587ffd672c4687e7581dad4b2f6c1bb2ad6b480cd9771ba2ff48e0b8c75d /etc/apt/keyrings/llvm.asc
echo 'deb [signed-by=/etc/apt/keyrings/llvm.asc] https://apt.llvm.org/noble/ llvm-toolchain-noble-21 main' >/etc/apt/sources.list.d/llvm.list
llvm='1:21.1.8~++20251221032922+2078da43e25a-1~exp1~20251221153059.70'
packages=("clang-21=$llvm" "lld-21=$llvm" "llvm-21=$llvm" build-essential
    binutils=2.42-4ubuntu2.12 util-linux=2.39.3-9ubuntu6.7 procps file unzip
    linux-tools-6.8.0-163=6.8.0-163.163 python3=3.12.3-0ubuntu2.1
    python3.12-minimal=3.12.3-1ubuntu0.19 jq=1.7.1-3ubuntu0.24.04.4
    wrk=4.1.0-4build2 gzip=1.12-1ubuntu3.2 zlib1g=1:1.3.dfsg-3.1ubuntu2.3)
apt-get "${apt_opts[@]}" update -qq
if ! apt-get --simulate install --no-install-recommends "${packages[@]}" >/dev/null; then
    echo 'Using the frozen Ubuntu archive'
    cat >/etc/apt/sources.list.d/ubuntu.sources <<'EOF'
Types: deb
URIs: https://snapshot.ubuntu.com/ubuntu/20261224T010000Z/
Suites: noble noble-updates noble-security
Components: main universe
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
EOF
    apt-get "${apt_opts[@]}" update -qq
fi
apt-get "${apt_opts[@]}" install -y -qq --no-install-recommends "${packages[@]}"
apt-get clean
rm -rf /var/lib/apt/lists/*
for name in clang clang++ ld.lld lld llvm-objdump llvm-size llvm-nm llvm-strip; do
    ln -sf "/usr/bin/$name-21" "/usr/local/bin/$name"
done
# Ubuntu's generic wrapper looks for a package matching the guest kernel.
# Use the pinned version of the userspace tool even under a microVM kernel.
perf=/usr/lib/linux-tools-6.8.0-163/perf
test -x "$perf"
ln -sf "$perf" /usr/local/bin/perf

rust_component() {
    local id=$1-1.94.1-x86_64-unknown-linux-gnu
    fetch "https://static.rust-lang.org/dist/2026-03-26/$id.tar.xz" "$2" "$tmp/$id.tar.xz"
    tar -xJf "$tmp/$id.tar.xz" -C "$tmp"
    "$tmp/$id/install.sh" --prefix=/usr/local --disable-ldconfig
}
rust_component rustc 0a6b16ca476461c6238f48efcb74a7aa08a3983e61adf587f208ba48504d87e1
rust_component rust-std 74109ee2c19098f1d7122087dd338a8f643203b3ce678c9d58169db733e17a03
rust_component cargo 03595624775204f80ff3a67986f69c8918e4cd311877ced635108888013a1e39
ldconfig
install -d /opt/zig /opt/blood
fetch https://ziglang.org/download/0.14.1/zig-x86_64-linux-0.14.1.tar.xz \
    24aeeec8af16c381934a6cd7d95c807a8cb2cf7df9fa40d359aa884195c4716c "$tmp/zig.tar.xz"
tar -xJf "$tmp/zig.tar.xz" --strip-components=1 -C /opt/zig
ln -sf /opt/zig/zig /usr/local/bin/zig
fetch https://github.com/anomalyco/blood/releases/download/v0.0.21/blood-0.0.21-linux-x86_64.tar.gz \
    d04da5052614a835d88a8b8f8e6a49d1a0351bdb8d20b0428f71d397247ab53c "$tmp/blood.tar.gz"
tar -xzf "$tmp/blood.tar.gz" -C /opt/blood
test -f /opt/blood/std-store/sysroot.k2
chmod +x /opt/blood/blood
ln -sf /opt/blood/blood /usr/local/bin/blood

if ! id user >/dev/null 2>&1; then useradd -m -s /bin/bash user; fi
install -d -o user -g user /workspace /opt/cargo
cd /opt/langbench/http
touch main.rs
runuser -u user -- env CARGO_HOME=/opt/cargo CARGO_NET_RETRY=5 cargo fetch --locked --target x86_64-unknown-linux-gnu
runuser -u user -- env CARGO_HOME=/opt/cargo cargo metadata --offline --locked --format-version 1 --filter-platform x86_64-unknown-linux-gnu >/dev/null
rm main.rs
cd ..
dpkg-query -W -f='${binary:Package}=${Version}\n' >packages.txt
rustc -vV
cargo -V
clang++ --version
ld.lld --version
zig version
blood --version
python3 --version
jq --version
test "$(echo '123456789012345678901' | jq -c .)" = '123456789012345678901'
perf --version
echo 'langbench tools ready'
