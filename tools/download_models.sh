#!/usr/bin/env bash
# Download the Piper voice used for spoken replies (Whisper and wake-word
# models download automatically on first start).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p models/piper
BASE=https://huggingface.co/rhasspy/piper-voices/resolve/main
VOICE=${1:-en/en_US/lessac/medium/en_US-lessac-medium}
name=$(basename "$VOICE")
for ext in onnx onnx.json; do
  [ -f "models/piper/$name.$ext" ] || curl -fL -o "models/piper/$name.$ext" "$BASE/$VOICE.$ext"
done
echo "Voice saved to models/piper/$name.onnx"
if [ $# -eq 0 ]; then
  # Default run: also the Hindi reply voice and the Vosk model for custom wake phrases
  "$0" hi/hi_IN/pratham/medium/hi_IN-pratham-medium >/dev/null
  if ! ls -d models/vosk/vosk-model* >/dev/null 2>&1; then
    mkdir -p models/vosk
    curl -fL -o models/vosk/m.zip https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
    (cd models/vosk && unzip -q m.zip && rm m.zip)
  fi
  echo "Hindi voice and wake-phrase model ready."
fi
echo "Other voices: $0 <lang/region/name/quality/file> — list at https://huggingface.co/rhasspy/piper-voices/tree/main"
