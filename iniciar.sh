#!/bin/bash
# dynamicschool.ai — sobe a plataforma com um comando: ./iniciar.sh
# Cria o ambiente Python na primeira vez, instala o que faltar e impede o Mac de dormir enquanto roda.
set -e
cd "$(dirname "$0")"
command -v deactivate >/dev/null 2>&1 && deactivate || true
if [ ! -x .venv/bin/python ]; then
  echo "Criando o ambiente Python (só na primeira vez)..."
  python3 -m venv .venv
fi
source .venv/bin/activate
HASH=$(shasum requirements.txt | cut -d' ' -f1)
if [ "$(cat .venv/.req_hash 2>/dev/null)" != "$HASH" ]; then
  echo "Instalando as bibliotecas (pode levar alguns minutos)..."
  python -m pip install -q --upgrade pip
  python -m pip install -r requirements.txt
  echo "$HASH" > .venv/.req_hash
fi
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "Aviso: ffmpeg não encontrado. Vídeos dos alertas e áudio não vão funcionar. Instale com: brew install ffmpeg"
fi
exec caffeinate -dimsu python run.py "$@"
