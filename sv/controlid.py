"""Integração com terminais faciais Control iD (iDFace / iDBlock com iDFace).

Dois modos, podem rodar juntos (eventos repetidos são ignorados):
  1. Polling: login.fcgi + load_objects.fcgi (access_logs). Não exige configurar nada no terminal.
  2. Monitor (push): o terminal envia POST para /api/notifications/dao e /api/notifications/catra_event
     deste servidor. Configure no terminal: Monitor -> host/porta deste servidor.

Só chegam aqui ID, horário e evento. O modelo facial fica no terminal.
Evento 7 = acesso concedido. Demais códigos ficam como 'nao_identificado' para a portaria.
"""
import logging
import threading
import time

import requests

from . import access, alerts, db

log = logging.getLogger("controlid")
GRANTED = 7
_seen: set = set()
_seen_lock = threading.Lock()


def _first_time(dev_id, log_id):
    with _seen_lock:
        k = (dev_id, str(log_id))
        if k in _seen:
            return False
        _seen.add(k)
        if len(_seen) > 50000:
            _seen.clear()
        return True


def handle_log(dev, values):
    """values: dict de um access_log (campos podem vir como string)."""
    log_id = values.get("id")
    if log_id is not None and not _first_time(dev["id"], log_id):
        return
    code = int(values.get("event", 0) or 0)
    user_id = str(values.get("user_id", "0") or "0")
    dev_t = float(values.get("time", 0) or 0)
    now = time.time()
    # O relógio do terminal pode estar diferente (ou em hora local); a janela da câmera usa o relógio do servidor.
    ts = dev_t if abs(dev_t - now) < 5 else now
    if code == GRANTED and user_id != "0":
        access.on_access(dev, log_id, user_id, ts, code, granted=True)
    elif code in (3, 6, 10):     # não identificado, negado, acesso não identificado
        access.on_access(dev, log_id, user_id, ts, code, granted=False)


class Poller(threading.Thread):
    def __init__(self, dev, stop_all: threading.Event):
        super().__init__(daemon=True, name=f"cid-{dev['id']}")
        self.dev, self.stop_all, self.stop = dev, stop_all, threading.Event()
        self.base = dev["host"].rstrip("/")
        self.session = None
        self.last_id = None
        self.status = "iniciando"
        self.fail_since = None

    def _login(self):
        r = requests.post(self.base + "/login.fcgi",
                          json={"login": self.dev.get("login", "admin"), "password": self.dev.get("password", "admin")},
                          timeout=5)
        r.raise_for_status()
        self.session = r.json()["session"]

    def _load(self, where):
        r = requests.post(self.base + "/load_objects.fcgi", params={"session": self.session},
                          json={"object": "access_logs", "where": {"access_logs": where}}, timeout=5)
        if r.status_code in (401, 403) or "session" in r.text.lower() and r.status_code >= 400:
            self.session = None
            raise RuntimeError("sessão expirada")
        r.raise_for_status()
        return r.json().get("access_logs", [])

    def run(self):
        period = float(self.dev.get("poll_s", 1))
        while not (self.stop.is_set() or self.stop_all.is_set()):
            try:
                if not self.session:
                    self._login()
                    log.info("[%s] sessão aberta em %s", self.dev["id"], self.base)
                if self.last_id is None:
                    # começa do presente: não reprocessa o histórico do terminal
                    logs = self._load({"time": {">": int(time.time()) - 5}})
                    self.last_id = max([int(x["id"]) for x in logs] + [0])
                    if self.last_id == 0:
                        logs = self._load({"id": {">": 0}})
                        self.last_id = max([int(x["id"]) for x in logs] + [0])
                    logs = []
                else:
                    logs = self._load({"id": {">": self.last_id}})
                for item in sorted(logs, key=lambda x: int(x["id"])):
                    self.last_id = max(self.last_id, int(item["id"]))
                    handle_log(self.dev, item)
                self.status, self.fail_since = "online", None
            except Exception as e:  # noqa: BLE001
                self.status = f"erro: {str(e)[:120]}"
                self.session = None
                self.fail_since = self.fail_since or time.time()
                if time.time() - self.fail_since > 30:
                    alerts.raise_alert(self.dev["id"], self.dev.get("nome", self.dev["id"]), "catraca_offline",
                                       {"host": self.base, "erro": str(e)[:200]}, cooldown=900)
                self.stop.wait(3)
                continue
            self.stop.wait(period)


POLLERS: dict = {}


def test_device(host, login, password):
    base = host.rstrip("/")
    r = requests.post(base + "/login.fcgi", json={"login": login, "password": password}, timeout=5)
    r.raise_for_status()
    s = r.json()["session"]
    r2 = requests.post(base + "/load_objects.fcgi", params={"session": s},
                       json={"object": "access_logs", "where": {"access_logs": {"time": {">": int(time.time()) - 86400}}}},
                       timeout=8)
    r2.raise_for_status()
    return {"ok": True, "registros_24h": len(r2.json().get("access_logs", []))}


def device_for(device_id=None, ip=None):
    devs = db.devices(only_enabled=True)
    for d in devs:
        if device_id and str(d.get("device_id") or "") == str(device_id):
            return d
    for d in devs:
        if ip and f"//{ip}" in d.get("host", "") + "/":
            return d
    for d in devs:
        if ip and ip in d.get("host", ""):
            return d
    return devs[0] if len(devs) == 1 else None


def monitor_dao(body, ip):
    """POST /api/notifications/dao (Monitor do Control iD)."""
    n = 0
    for ch in body.get("object_changes", []) or []:
        if ch.get("object") != "access_logs" or ch.get("type") != "inserted":
            continue
        v = ch.get("values", {}) or {}
        dev = device_for(v.get("device_id") or body.get("device_id"), ip)
        if dev:
            handle_log(dev, v)
            n += 1
    return n


def monitor_catra(body, ip):
    """POST /api/notifications/catra_event: confirmação de giro do iDBlock."""
    ev = body.get("event", {}) or {}
    name = str(ev.get("name", "")).upper()
    dev = device_for(body.get("device_id"), ip)
    if dev and "TURN" in name:
        access.record_turn(dev["id"], time.time())
    return True
