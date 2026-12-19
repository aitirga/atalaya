#!/usr/bin/env bash
# Install the higher-capacity multi-view checkpoint without replacing the low-memory fallback.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
dir=depth-anything/DA3-GIANT-1.1
revision=72ee9f89ce4e50d704e9d55ee9c646ec8dc25a19
sha=1e47a08338ca73a6d6a21d37fd060b26b993b672bc6ddf6295fe474df2592001
mkdir -p "$dir"
for f in config.json model.safetensors; do
  if [[ -s "$dir/$f" ]]; then continue; fi
  curl -fsSL --retry 3 --connect-timeout 20 --speed-limit 2048 --speed-time 45 -C - \
    "https://huggingface.co/$dir/resolve/$revision/$f" -o "$dir/$f.part"
  if [[ "$f" == model.safetensors ]] && ! echo "$sha  $dir/$f.part" | sha256sum --check; then
    rm -f "$dir/$f.part"
    exit 1
  fi
  mv "$dir/$f.part" "$dir/$f"
done
echo "$sha  $dir/model.safetensors" | sha256sum --check
touch "$dir/.ready"
