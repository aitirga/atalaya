#!/usr/bin/env bash
# Fetch public ModelScope weights into the worker. Never load a partial or unverified file.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
mkdir -p advanced
cd advanced
fetch_weight() {
  local sum="$1" path="$2" model="${2%%/*}" file="${2#*/}"
  mkdir -p "$(dirname "$path")"
  if [[ -f "$path" ]] && echo "$sum  $path" | sha256sum --check --status; then return; fi
  echo "Downloading $path"
  curl -fsSL --connect-timeout 15 --speed-limit 2048 --speed-time 45 --retry 3 -C - \
    "https://www.modelscope.cn/models/facebook/$model/resolve/master/$file" -o "$path.part"
  if ! echo "$sum  $path.part" | sha256sum --check; then
    rm -f "$path.part"
    return 1
  fi
  mv "$path.part" "$path"
}
export -f fetch_weight
xargs -n 2 -P 3 bash -ec 'fetch_weight "$1" "$2"' _ < ../advanced.sha256
sha256sum --check ../advanced.sha256
cd ..
mkdir -p code
checkout() {
  local repo="$1" rev="$2" src="code/$1"
  if [[ ! -d "$src" ]]; then
    git init -q "$src"
    git -C "$src" remote add origin "https://github.com/facebookresearch/$repo.git"
    git -C "$src" sparse-checkout init --cone
    git -C "$src" sparse-checkout set "${repo//-/_}"
    git -C "$src" fetch --filter=blob:none --depth=1 origin "$rev"
    git -C "$src" checkout --detach "$rev"
  fi
  test "$(git -C "$src" rev-parse HEAD)" = "$rev"
}
checkout sam3 8a0d491a3db545df8ef4a72893a01dbb5de8a33d
checkout sam-3d-body b5c765a0d89d789985e186d396315e7590887b94
checkout dinov3 6876159a11b4df116f30f667f8c9888617df0751
uv_bin=${UV_BIN:-uv}
if [[ -x ./uv ]]; then uv_bin=./uv; fi
"$uv_bin" pip freeze --python .venv/bin/python | grep -E '^[a-zA-Z0-9._-]+==' | grep -v '^setuptools==' > baseline.txt
"$uv_bin" pip install --python .venv/bin/python -c baseline.txt setuptools==80.10.2 timm==1.0.32 ftfy==6.1.1 iopath==0.1.10 \
  decord psutil pycocotools yacs pytorch-lightning==2.6.6 roma braceexpand loguru termcolor
.venv/bin/python local_dino.py
.venv/bin/python -c 'import advanced, sam3, sam_3d_body'
touch advanced/.ready
