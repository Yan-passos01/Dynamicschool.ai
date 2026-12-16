"""Checa a instalação antes de subir o sistema: cada câmera RTSP (vídeo e áudio) e cada terminal Control iD.

  python tools/checar_instalacao.py
  python tools/checar_instalacao.py --config outro.yaml
"""
import argparse
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sv import config, db  # noqa: E402
from sv.video import mask as _mask  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--config")
args = ap.parse_args()
config.load(args.config)
db.init(config.path(config.get("armazenamento", "db", default="data/epic.db")))
CAMS = db.cameras(only_enabled=True) or [dict(c, audio=c.get("audio"), id=c.get("id", c["nome"]))
                                         for c in config.get("cadastro_inicial", "cameras", default=[])]
DEVS = db.devices(only_enabled=True) or config.get("cadastro_inicial", "terminais", default=[])

if not shutil.which("ffprobe"):
    sys.exit("ffprobe não encontrado. Instale com: brew install ffmpeg")


def probe(cam):
    src = str(cam["source"])
    rtsp = src.startswith("rtsp")
    if not rtsp:
        src = str(config.path(src))
    cmd = ["ffprobe", "-v", "error"] + (["-rtsp_transport", "tcp", "-timeout", "8000000"] if rtsp else []) + \
          ["-show_entries", "stream=codec_type,codec_name,width,height,avg_frame_rate,sample_rate",
           "-of", "json", src]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        return cam, None, "tempo esgotado"
    if out.returncode != 0:
        return cam, None, (out.stderr.strip().splitlines() or ["erro"])[-1][:120]
    return cam, json.loads(out.stdout or "{}").get("streams", []), ""


ok_all = True
print("\nCÂMERAS")
with ThreadPoolExecutor(10) as ex:
    for cam, streams, err in ex.map(probe, CAMS):
        nome = f"{cam.get('nome', cam['id'])} ({cam['id']})"
        if streams is None:
            ok_all = False
            print(f"  FALHA  {nome}: {err}\n         {_mask(cam['source'])}")
            continue
        v = next((s for s in streams if s.get("codec_type") == "video"), None)
        a = next((s for s in streams if s.get("codec_type") == "audio"), None)
        vtxt = f"{v.get('codec_name')} {v.get('width')}x{v.get('height')}" if v else "SEM VÍDEO"
        atxt = f"{a.get('codec_name')} {a.get('sample_rate')} Hz" if a else "sem áudio"
        flag = "OK   "
        notes = []
        if cam.get("audio") and not a:
            flag, ok_all = "AVISO", False
            notes.append("áudio autorizado, mas o stream não tem áudio: ative 'Video & Audio' no perfil do stream")
        if a and a.get("codec_name") in ("pcm_mulaw", "pcm_alaw") and cam.get("audio"):
            notes.append("G.711 a 8 kHz: transcrição fica pior; prefira AAC se a câmera oferecer")
        if v and int(v.get("width") or 0) > 1920:
            notes.append("resolução alta: use o substream para análise")
        print(f"  {flag}  {nome}: vídeo {vtxt} · {atxt}")
        for n in notes:
            print(f"         - {n}")

print("\nTERMINAIS CONTROL iD")
for d in DEVS:
    base = d["host"].rstrip("/")
    try:
        r = requests.post(base + "/login.fcgi", json={"login": d.get("login"), "password": d.get("password")},
                          timeout=5)
        r.raise_for_status()
        s = r.json()["session"]
        r2 = requests.post(base + "/load_objects.fcgi", params={"session": s},
                           json={"object": "access_logs", "where": {"access_logs": {"id": {">": 0}}}}, timeout=8)
        r2.raise_for_status()
        n = len(r2.json().get("access_logs", []))
        print(f"  OK     {d.get('nome', d['id'])} ({base}): login ok, {n} registros de acesso no terminal")
    except Exception as e:  # noqa: BLE001
        ok_all = False
        print(f"  FALHA  {d.get('nome', d['id'])} ({base}): {str(e)[:140]}")
    if d.get("camera_portao") and d["camera_portao"] not in {c["id"] for c in CAMS}:
        ok_all = False
        print(f"         - camera_portao '{d['camera_portao']}' não existe na lista de câmeras")

n = db.q("SELECT COUNT(*) n FROM students", one=True)["n"]
print(f"\nCADASTRO\n  {'OK   ' if n else 'AVISO'}  {n} alunos no banco (Cadastros > Alunos)")
print("\nTudo pronto." if ok_all else "\nCorrija os itens acima antes do piloto.")
