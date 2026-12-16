#!/usr/bin/env bash
# Publica vídeos locais como câmeras RTSP (com áudio) para testar sem câmera real.
#   brew install mediamtx ffmpeg
#   ./tools/rtsp_teste.sh videos/sala.mp4 videos/corredor.mp4
# Cada arquivo vira rtsp://127.0.0.1:8554/<nome-do-arquivo-sem-extensao>
# Sem argumentos: gera dois streams sintéticos (barras + tom) em /sala12 e /corredor.
set -euo pipefail
command -v mediamtx >/dev/null || { echo "Instale: brew install mediamtx"; exit 1; }
command -v ffmpeg  >/dev/null || { echo "Instale: brew install ffmpeg"; exit 1; }

mediamtx >/tmp/mediamtx.log 2>&1 &
PIDS=($!)
trap 'kill ${PIDS[@]} 2>/dev/null' EXIT
sleep 1.5

if [ "$#" -eq 0 ]; then
  for name in sala12 corredor; do
    ffmpeg -nostdin -loglevel error -re -f lavfi -i "testsrc2=size=1280x720:rate=15" \
      -f lavfi -i "sine=frequency=440:sample_rate=16000" \
      -c:v libx264 -preset veryfast -tune zerolatency -g 30 -c:a aac -b:a 64k \
      -f rtsp -rtsp_transport tcp "rtsp://127.0.0.1:8554/$name" &
    PIDS+=($!); echo "rtsp://127.0.0.1:8554/$name (sintético)"
  done
else
  for f in "$@"; do
    name=$(basename "${f%.*}")
    ffmpeg -nostdin -loglevel error -re -stream_loop -1 -i "$f" \
      -c:v libx264 -preset veryfast -tune zerolatency -g 30 -c:a aac -ar 16000 -b:a 64k \
      -f rtsp -rtsp_transport tcp "rtsp://127.0.0.1:8554/$name" &
    PIDS+=($!); echo "rtsp://127.0.0.1:8554/$name  <-  $f"
  done
fi
echo "Streams no ar. Ctrl+C para parar."
wait
