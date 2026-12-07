#!/usr/bin/env bash
set -euo pipefail
NAME="${1:-fw-p2a}"
SCRIPT="/home/enjalot/code/latent-hunt-lab-text2d/pipeline/scale/colab_fineweb1b/phase2a_halo_24.py"
BASEMAP_TAR="/tmp/basemap_repo_fw.tar.gz"
EMEANS_TAR="/data2/hunt-lab/hexmap/build/treeoflife233m/emeans_contrib.tar.gz"
BOOT_PY="/tmp/boot_${NAME}.py"

cleanup() {
  rm -f "$BOOT_PY" "$BASEMAP_TAR"
  echo "[$NAME] stopping Colab session $NAME..."
  colab --auth=adc stop -s "$NAME" || true
}
trap cleanup EXIT

echo "[$NAME] packaging latent-basemap..."
tar -czf "$BASEMAP_TAR" -C /home/enjalot/code/latent-basemap basemap pyproject.toml

cat > "$BOOT_PY" <<'PYEOF'
import os, subprocess, sys, shutil
os.makedirs('/root/.config/rclone', exist_ok=True)
shutil.copy('/content/rclone.conf', '/root/.config/rclone/rclone.conf')
os.makedirs('/root/.cache/huggingface', exist_ok=True)
shutil.copy('/content/hf_token', '/root/.cache/huggingface/token')

if not shutil.which('rclone'):
    subprocess.run('curl -fsSL https://rclone.org/install.sh | bash', shell=True, check=True)
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'faiss-gpu-cu12', 'openTSNE>=1.0.4', 'scipy', 'scikit-learn', 'pyarrow'], check=True)

os.makedirs('/content/basemap_repo', exist_ok=True)
subprocess.run(['tar', '-xzf', '/content/basemap_repo.tar.gz', '-C', '/content/basemap_repo'], check=True)

import faiss
fdir = os.path.dirname(faiss.__file__)
subprocess.run(['tar', '-xzf', '/content/emeans_contrib.tar.gz', '-C', os.path.join(fdir, 'contrib')], check=True)
from faiss.contrib.e_means import Emeans
print('Verified faiss.contrib.e_means + openTSNE OK!', flush=True)

p = subprocess.Popen(
    [sys.executable, '-u', '/content/phase2a_halo_24.py',
     '--basemap-repo', '/content/basemap_repo',
     '--remote-root', 'gdrive:fineweb1b',
     '--work', '/content/work_fw_p2a'],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
)
for line in p.stdout:
    print(line, end='', flush=True)
rc = p.wait()
if rc != 0:
    raise SystemExit(rc)
PYEOF

echo "[$NAME] starting Colab A100 (fallback L4 if unavailable)..."
if ! colab --auth=adc new -s "$NAME" --gpu A100; then
  echo "[$NAME] A100 unavailable, falling back to L4..."
  colab --auth=adc new -s "$NAME" --gpu L4
fi

colab --auth=adc upload -s "$NAME" "$SCRIPT" /content/phase2a_halo_24.py
colab --auth=adc upload -s "$NAME" "$BASEMAP_TAR" /content/basemap_repo.tar.gz
colab --auth=adc upload -s "$NAME" "$EMEANS_TAR" /content/emeans_contrib.tar.gz
colab --auth=adc upload -s "$NAME" "$HOME/.config/rclone/rclone.conf" /content/rclone.conf
colab --auth=adc upload -s "$NAME" "$HOME/.cache/huggingface/token" /content/hf_token
sleep 3

colab --auth=adc exec -s "$NAME" --timeout 1800 -f "$BOOT_PY"
