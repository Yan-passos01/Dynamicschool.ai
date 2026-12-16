"""Liga, desliga e reinicia câmeras e terminais quando o cadastro muda (sem reiniciar o sistema)."""
import logging
import threading

from . import controlid, db
from .video import WORKERS, CameraWorker

log = logging.getLogger("supervisor")
STOP = threading.Event()
_lock = threading.Lock()


def _start_camera(cam):
    from .audio import AudioWorker
    w = CameraWorker(cam, STOP)
    WORKERS[cam["id"]] = w
    w.start()
    from . import sources
    if cam.get("audio") and sources.has_audio_input(cam["source"]):
        AudioWorker(cam, w).start()
    elif cam.get("audio"):
        w.status["audio"] = "sem microfone"


def stop_camera(cam_id):
    w = WORKERS.pop(cam_id, None)
    if w:
        w.stop.set()


def reload_camera(cam_id):
    with _lock:
        stop_camera(cam_id)
        cam = db.camera(cam_id)
        if cam and cam["enabled"]:
            _start_camera(cam)
            log.info("câmera %s (re)iniciada", cam_id)


def stop_device(dev_id):
    p = controlid.POLLERS.pop(dev_id, None)
    if p:
        p.stop.set()


def reload_device(dev_id):
    with _lock:
        stop_device(dev_id)
        d = db.device(dev_id)
        if d and d["enabled"]:
            p = controlid.Poller(d, STOP)
            controlid.POLLERS[dev_id] = p
            p.start()
            log.info("terminal %s (re)iniciado", dev_id)


def start_all(cameras=True):
    if cameras:
        for cam in db.cameras(only_enabled=True):
            _start_camera(cam)
    for d in db.devices(only_enabled=True):
        reload_device(d["id"])
