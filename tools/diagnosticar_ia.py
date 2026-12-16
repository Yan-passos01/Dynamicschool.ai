"""Diagnóstico da IA: reenvia o pedido de um alerta e mostra a resposta crua da API.

  python tools/diagnosticar_ia.py --alerta 13
  python tools/diagnosticar_ia.py --alerta 13 --simples        # pedido curto SIM/NÃO
  python tools/diagnosticar_ia.py --alerta 13 --sem-mosaico    # envia os quadros separados
"""
import argparse
import json
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sv import config, db, settings, vlm  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--alerta", type=int, required=True)
ap.add_argument("--config")
ap.add_argument("--simples", action="store_true")
ap.add_argument("--sem-mosaico", action="store_true")
args = ap.parse_args()
config.load(args.config)
db.init(config.path(config.get("armazenamento", "db", default="data/epic.db")))
cfg = dict(settings.get("ia"))
if args.sem_mosaico:
    settings._cache["ia"] = {**cfg, "mosaico": False}

a, model, label, content = vlm.build_request(args.alerta, simple=args.simples)
imgs = sum(1 for c in content if c["type"] == "image_url")
aud = [c for c in content if c["type"] == "input_audio"]
body = {"model": model, "temperature": 0, "max_tokens": 1024,
        "messages": [{"role": "system", "content": vlm.SYSTEM}, {"role": "user", "content": content}]}
if not args.simples:
    body["response_format"] = {"type": "json_schema", "json_schema": {"name": "revisao_alerta", "schema": vlm.SCHEMA}}
print(f"Alerta #{a['id']} · {a['title']} · {label}")
print(f"Pedido: {imgs} imagem(ns), {len(aud)} áudio(s), {len(json.dumps(body)) // 1024} KB")
print("Texto enviado:\n  " + content[0]["text"][:600].replace("\n", "\n  "))
t0 = time.time()
r = requests.post(cfg["base_url"].rstrip("/") + "/chat/completions", json=body, timeout=cfg.get("timeout_s", 60),
                  headers={"Authorization": "Bearer " + cfg.get("api_key", ""), "Content-Type": "application/json"})
print(f"\nHTTP {r.status_code} em {time.time() - t0:.1f} s")
try:
    data = r.json()
    data.pop("model", None)
    print(vlm._clean(json.dumps(data, ensure_ascii=False, indent=2), 4000))
    msg, _, _ = vlm._final_text(data)
    print("\nResposta final usada:", msg[:500] or "(vazia)")
    print("Interpretação:", vlm._parse(msg))
except Exception as e:  # noqa: BLE001
    print("Resposta:", vlm._clean(r.text, 2000))
    print("Falha ao interpretar:", vlm._clean(str(e)))
