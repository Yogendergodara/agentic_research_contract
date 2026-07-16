#!/bin/sh
# Resilient CPU torch install for Docker builds.
# pip alone often fails with IncompleteRead on the ~190MB wheel over flaky links;
# curl -C - resumes the download, then pip installs the local wheel.
set -eu

TORCH_VERSION="${TORCH_VERSION:-2.13.0}"
PY_TAG="${TORCH_PY_TAG:-cp311}"
# Local filename must be a valid PEP 427 wheel name (+ not %2B).
WHEEL_FILE="torch-${TORCH_VERSION}+cpu-${PY_TAG}-${PY_TAG}-manylinux_2_28_x86_64.whl"
# URL path uses percent-encoding for '+'.
WHEEL_URL_NAME="torch-${TORCH_VERSION}%2Bcpu-${PY_TAG}-${PY_TAG}-manylinux_2_28_x86_64.whl"
WHEEL_URL="${TORCH_CPU_WHEEL_URL:-https://download.pytorch.org/whl/cpu/${WHEEL_URL_NAME}}"
DEST="${TORCH_WHEEL_PATH:-/tmp/${WHEEL_FILE}}"
MAX_ATTEMPTS="${TORCH_DOWNLOAD_ATTEMPTS:-15}"

echo "Downloading CPU torch ${TORCH_VERSION} from ${WHEEL_URL}"
rm -f "${DEST}"

attempt=1
while [ "${attempt}" -le "${MAX_ATTEMPTS}" ]; do
  if curl -fL \
      --retry 5 \
      --retry-all-errors \
      --retry-delay 3 \
      --connect-timeout 30 \
      --max-time 0 \
      -C - \
      -o "${DEST}" \
      "${WHEEL_URL}"; then
    size="$(wc -c < "${DEST}")"
    # Torch CPU wheels are typically >100MB; reject truncated files.
    if [ "${size}" -gt 100000000 ]; then
      echo "Downloaded ${size} bytes; installing local wheel ${DEST}"
      pip install --no-cache-dir "${DEST}"
      rm -f "${DEST}"
      python -c "import torch; print('torch ok', torch.__version__)"
      exit 0
    fi
    echo "Downloaded file too small (${size} bytes); retrying"
    rm -f "${DEST}"
  else
    echo "curl failed (attempt ${attempt}/${MAX_ATTEMPTS})"
  fi
  sleep $((attempt * 3))
  attempt=$((attempt + 1))
done

echo "curl resume download failed; falling back to pip retries" >&2
attempt=1
while [ "${attempt}" -le 8 ]; do
  if pip install --no-cache-dir --retries 5 --timeout 600 \
      "torch==${TORCH_VERSION}+cpu" \
      --index-url https://download.pytorch.org/whl/cpu; then
    python -c "import torch; print('torch ok', torch.__version__)"
    exit 0
  fi
  echo "pip torch install failed (attempt ${attempt}/8); retrying..." >&2
  sleep $((attempt * 10))
  attempt=$((attempt + 1))
done

echo "Failed to install CPU torch after all retries" >&2
exit 1
