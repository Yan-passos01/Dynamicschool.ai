"""dynamicschool.ai — sobe o sistema completo: painel + API, câmeras, áudio, terminais faciais, IA e WhatsApp.

  python run.py                  # usa config.yaml
  python run.py --sem-cameras    # só painel + terminais (útil para testar o acesso)

Câmeras, terminais, alunos e configurações são cadastrados pelo painel. O config.yaml só define o servidor,
os caminhos de dados e o cadastro inicial (usado apenas na primeira execução, com o banco vazio).
"""
import argparse
import logging
import threading

import uvicorn

from sv import config

ap = argparse.ArgumentParser()
ap.add_argument("--config")
ap.add_argument("--sem-cameras", action="store_true")
args = ap.parse_args()
config.load(args.config)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
for noisy in ("httpx", "urllib3", "ultralytics"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("run")

from sv import access, alerts, catalog, db, settings, supervisor, telegram, vlm  # noqa: E402
from sv.api import app  # noqa: E402
from sv.video import InferenceEngine  # noqa: E402

db.init(config.path(config.get("armazenamento", "db", default="data/epic.db")))
settings.init_auth(str(config.get("servidor", "senha_inicial", default="mvpepic")),
                   str(config.get("servidor", "senha_ia_inicial", default="epic-ia")))
db.ensure_codes()


def seed():
    """Primeira execução: importa câmeras, terminais e alunos do config.yaml."""
    if db.q("SELECT COUNT(*) n FROM cameras", one=True)["n"] == 0:
        for i, c in enumerate(config.get("cadastro_inicial", "cameras", default=[]) or []):
            an = catalog.default_config(c.get("analiticos", []))
            geo = {"linha": c.get("linha"), "zonas": c.get("zonas", [])}
            cid = c.get("id") or f"cam_{i + 1:02d}"
            db.save_camera({"id": cid, "nome": c["nome"], "source": c["source"], "fps": c.get("fps", 4),
                            "audio": c.get("audio", False), "enabled": True, "analytics": an, "geometry": geo,
                            "ordem": i})
        log.info("cadastro inicial: câmeras importadas do config.yaml")
    if db.q("SELECT COUNT(*) n FROM devices", one=True)["n"] == 0:
        for d in config.get("cadastro_inicial", "terminais", default=[]) or []:
            db.save_device({**d, "enabled": True})
    if db.q("SELECT COUNT(*) n FROM students", one=True)["n"] == 0:
        n = db.load_students(config.path(config.get("alunos_csv", default="data/alunos.csv")))
        log.info("%d alunos importados do CSV inicial", n)


seed()

stop = supervisor.STOP
threading.Thread(target=access.resolver_loop, args=(stop,), daemon=True).start()
threading.Thread(target=vlm.worker, args=(stop,), daemon=True).start()
threading.Thread(target=alerts.retention_loop, args=(stop,), daemon=True).start()
threading.Thread(target=telegram.bot_loop, args=(stop,), daemon=True).start()
supervisor.start_all(cameras=not args.sem_cameras)
if not args.sem_cameras:
    InferenceEngine(stop).start()

cams = db.cameras(only_enabled=True)
log.info("%d câmeras ativas, %d terminais, IA %s", len(cams), len(db.devices(only_enabled=True)),
         "ligada" if settings.get("ia").get("habilitada") else "desligada")
port = int(config.get("servidor", "port", default=8000))
log.info("Painel: http://localhost:%d", port)
if settings.auth().get("padrao"):
    log.warning("Senha do painel ainda é a inicial do config.yaml. Troque em Sistema.")
if settings.auth().get("ia_padrao"):
    log.warning("Senha da área de IA ainda é a inicial do config.yaml. Troque dentro da área de IA.")
try:
    uvicorn.run(app, host=config.get("servidor", "host", default="0.0.0.0"), port=port, log_level="warning")
finally:
    stop.set()
