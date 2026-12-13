#!/usr/bin/env bash
set -euo pipefail
NAME="$1"
GPU="$2"     # A100 or L4
SHARDS="$3"
KEEP_HOT="${4:-0}"
SCRIPT="/home/enjalot/code/latent-hunt-lab-text2d/pipeline/scale/colab_fineweb1b/phase2b_stream_place_1b.py"
UTILS="/home/enjalot/code/latent-hunt-lab-text2d/pipeline/scale/colab_fineweb1b/fw_text_utils.py"
BOOT_PY="/tmp/boot_${NAME}.py"

cleanup() {
  rm -f "$BOOT_PY"
  if [ "$KEEP_HOT" != "1" ]; then
    echo "[$NAME] stopping Colab session $NAME..."
    colab --auth=adc stop -s "$NAME" || true
  else
    echo "[$NAME] KEEP_HOT=1 — keeping Colab session $NAME alive for Rung 5!"
  fi
}
trap cleanup EXIT

cat > "$BOOT_PY" <<PYEOF
import os, subprocess, sys, shutil
os.makedirs('/root/.config/rclone', exist_ok=True)
shutil.copy('/content/rclone.conf', '/root/.config/rclone/rclone.conf')
os.makedirs('/root/.cache/huggingface', exist_ok=True)
shutil.copy('/content/hf_token', '/root/.cache/huggingface/token')
os.environ['HF_TOKEN'] = open('/content/hf_token').read().strip()
os.environ['HF_HUB_DOWNLOAD_TIMEOUT'] = '60'
os.environ['HF_HUB_ETAG_TIMEOUT'] = '30'

if not shutil.which('rclone'):
    subprocess.run('curl -fsSL https://rclone.org/install.sh | bash', shell=True, check=True)
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'huggingface_hub>=0.26', 'pyarrow>=15'], check=True)

p = subprocess.Popen(
    [sys.executable, '-u', '/content/phase2b_stream_place_1b.py', '--mode', 'worker', '--shards', '${SHARDS}', '--dl-workers', '3'],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
)
for line in p.stdout:
    print(line, end='', flush=True)
rc = p.wait()
if rc != 0:
    raise SystemExit(rc)
PYEOF

echo "[$NAME] starting Colab $GPU for shards $SHARDS..."
colab --auth=adc new -s "$NAME" --gpu "$GPU"

colab --auth=adc upload -s "$NAME" "$SCRIPT" /content/phase2b_stream_place_1b.py
colab --auth=adc upload -s "$NAME" "$UTILS" /content/fw_text_utils.py
colab --auth=adc upload -s "$NAME" "$HOME/.config/rclone/rclone.conf" /content/rclone.conf
colab --auth=adc upload -s "$NAME" "$HOME/.cache/huggingface/token" /content/hf_token
sleep 3

colab --auth=adc exec -s "$NAME" --timeout 1800 -f "$BOOT_PY"
