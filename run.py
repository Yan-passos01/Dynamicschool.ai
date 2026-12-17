"""dynamicschool.ai — sobe o sistema completo: painel + API, câmeras, áudio, terminais faciais, IA e WhatsApp.

  python run.py                  # usa config.yaml
  python run.py --sem-cameras    # só painel + terminais (útil para testar o acesso)

Câmeras, terminais, alunos e configurações são cadastrados pelo painel. O config.yaml só define o servidor,
os caminhos de dados e o cadastro inicial (usado apenas na primeira execução, com o banco vazio).
"""
import argparse
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import webbrowser

os.environ.setdefault("OPENCV_LOG_LEVEL", "OFF")  # sem avalanche de avisos quando a webcam está fechada

_FALTANDO = []
for _mod, _pip in [("fastapi", "fastapi"), ("uvicorn", "uvicorn"), ("multipart", "python-multipart"), ("yaml", "pyyaml"),
                   ("requests", "requests"), ("numpy", "numpy"), ("cv2", "opencv-python"), ("ultralytics", "ultralytics")]:
    try:
        __import__(_mod)
    except ImportError:
        _FALTANDO.append(_pip)
if _FALTANDO:
    print("\nFaltam bibliotecas: " + ", ".join(_FALTANDO))
    print("Rode na pasta do projeto:  ./iniciar.sh   (ou: pip install -r requirements.txt)\n")
    sys.exit(1)

import uvicorn  # noqa: E402

from sv import config

ap = argparse.ArgumentParser()
ap.add_argument("--config")
ap.add_argument("--sem-cameras", action="store_true")
ap.add_argument("--porta", type=int, help="porta do painel (padrão: a do config.yaml)")
ap.add_argument("--sem-navegador", action="store_true", help="não abre o navegador sozinho")
ap.add_argument("--manter-ligado", action="store_true", help="não encerra quando a aba do painel é fechada (monitoramento 24 h)")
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
host = config.get("servidor", "host", default="0.0.0.0")
port = args.porta or int(config.get("servidor", "port", default=8000))


def _livre(p):
    # no macOS outro programa pode estar só em 127.0.0.1: testa conectando, além de tentar reservar a porta
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as c_:
        c_.settimeout(0.3)
        if c_.connect_ex(("127.0.0.1", p)) == 0:
            return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s_:
        try:
            s_.bind(("0.0.0.0" if host in ("0.0.0.0", "") else host, p))
            return True
        except OSError:
            return False


if not _livre(port):
    pedida = port
    port = next((p for p in range(pedida + 1, pedida + 50) if _livre(p)), None)
    if port is None:
        log.error("Portas %d a %d ocupadas. Feche outros programas ou use: python run.py --porta 8500", pedida, pedida + 49)
        sys.exit(1)
    log.warning("A porta %d já está em uso por outro programa. O painel vai abrir na porta %d.", pedida, port)

url = f"http://localhost:{port}"
log.info("Painel: %s", url)
if settings.auth().get("padrao"):
    log.warning("Senha do painel ainda é a inicial do config.yaml. Troque em Sistema.")
if settings.auth().get("ia_padrao"):
    log.warning("Senha da área de IA ainda é a inicial do config.yaml. Troque dentro da área de IA.")


def abrir_navegador():
    chrome = [p for p in ("/Applications/Google Chrome.app", os.path.expanduser("~/Applications/Google Chrome.app")) if os.path.exists(p)]
    if sys.platform == "darwin" and chrome:
        subprocess.Popen(["open", "-a", "Google Chrome", url])
    else:
        webbrowser.open(url)


if not args.sem_navegador:
    threading.Timer(2.5, abrir_navegador).start()
from sv import abas  # noqa: E402
if not args.manter_ligado:
    abas.ATIVO = True
    threading.Thread(target=abas.vigiar, args=(stop, lambda: os.kill(os.getpid(), signal.SIGINT)), daemon=True).start()
    log.info("Ao fechar a aba do painel, o sistema se encerra. Para deixar ligado direto: ./iniciar.sh --manter-ligado")
print(f"\n  Abra no navegador: {url}\n  Para parar: feche a aba do painel ou aperte Ctrl+C\n", flush=True)
try:
    uvicorn.run(app, host=host, port=port, log_level="warning")
finally:
    stop.set()
