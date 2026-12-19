#!/usr/bin/env bash
# From the worker directory in Ubuntu on WSL. No daemon or inbound port.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
uv_bin=${UV_BIN:-uv}
if [[ -x ./uv ]]; then uv_bin=./uv; fi
test -x .venv/bin/python || "$uv_bin" venv --python 3.12
"$uv_bin" pip install --python .venv/bin/python torch==2.9.1 torchvision==0.24.1 --torch-backend cu128
"$uv_bin" pip install --python .venv/bin/python transformers==4.57.6 'numpy<2' 'opencv-python-headless<4.12' einops omegaconf evo e3nn plyfile pillow_heif trimesh imageio moviepy==1.0.3 'pillow<13' 'huggingface_hub<1' pycolmap addict pynacl
"$uv_bin" pip install --python .venv/bin/python --no-deps "depth-anything-3 @ git+https://github.com/ByteDance-Seed/Depth-Anything-3@3d835ec1a5802d64a8b8b15f817a1ab54809bfe4"
for model in facebook/sam2.1-hiera-large/665f8e2ad61cf5f53d65644ff27c8ee525124610 depth-anything/DA3-LARGE-1.1/0e109ae307c5982f319a67cf6f9f99ccdc0ec97c; do
  dir=${model%/*}
  mkdir -p "$dir"
  files=(config.json model.safetensors)
  if [[ $dir == facebook/* ]]; then files+=(preprocessor_config.json processor_config.json); fi
  for f in "${files[@]}"; do
    if [[ ! -s "$dir/$f" ]]; then
      curl -fsSL --retry 3 -o "$dir/$f.part" "https://huggingface.co/$dir/resolve/${model##*/}/$f"
      mv "$dir/$f.part" "$dir/$f"
    fi
  done
done
sha256sum --check <<'DIGESTS'
dc407dce21301fd94abb395c5099b4f2c455fdc8a8f261ac3d0ea6d4cd197230  facebook/sam2.1-hiera-large/model.safetensors
739905c423cf0d6ccaf9e61a8401d82ba1ac32d7f4d3ee6dca8f92b377633f64  depth-anything/DA3-LARGE-1.1/model.safetensors
DIGESTS
.venv/bin/python worker.py --provision > worker.pub
dir=$(wslpath "$(/mnt/c/Windows/System32/cmd.exe /c 'echo %LOCALAPPDATA%' 2>/dev/null | tr -d '\r')")/atalaya-pc
test -d "$dir"
cp worker.pub "$dir/vision.pub"
