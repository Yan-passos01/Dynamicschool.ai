"""Fluxo de acesso: reconhecimento facial na catraca -> câmera confirma a passagem -> regras -> WhatsApp.

Resultados possíveis de um evento:
  aguardando_camera  ainda dentro da janela de confirmação
  validado           1 rosto reconhecido + passagem confirmada -> aviso enviado
  retido             mais pessoas cruzaram que rostos reconhecidos (carona) -> portaria decide
  retido_sem_camera  câmera do portão offline e exigir_camera=true -> portaria decide
  sem_passagem       rosto reconhecido mas ninguém cruzou -> sem aviso
  nao_identificado   rosto não reconhecido / acesso negado -> só registro para a portaria
  duplicado          aviso já enviado para o aluno há pouco
  sem_cadastro       user_id sem aluno ou sem telefone
  liberado / descartado  decisão humana
"""
import logging
import threading
import time
from collections import defaultdict, deque

from . import alerts, db, notify, settings

log = logging.getLogger("access")
_crossings = defaultdict(deque)     # cam_id -> deque[(t, sentido)]
_turns = defaultdict(deque)         # device_id -> deque[t] (catra_event do iDBlock)
_lock = threading.Lock()


def record_crossing(cam_id, t, sentido):
    with _lock:
        q = _crossings[cam_id]
        q.append((t, sentido))
        while q and q[0][0] < t - 300:
            q.popleft()
    log.debug("passagem %s em %s", sentido, cam_id)


def record_turn(device_id, t):
    with _lock:
        _turns[device_id].append(t)
        while _turns[device_id] and _turns[device_id][0] < t - 300:
            _turns[device_id].popleft()


def _device(dev_id):
    return db.device(dev_id) or {}


def on_access(dev, log_id, user_id, ts, event_code, granted):
    """Chamado pelo poller ou pelo endpoint de Monitor do Control iD."""
    st = db.q("SELECT * FROM students WHERE user_id=?", (str(user_id),), one=True) or {}
    if granted:
        result, note = "aguardando_camera", ""
    else:
        result, note = "nao_identificado", f"evento Control iD {event_code}"
    aid = db.x("INSERT INTO access_events (ts,device_id,device_name,sentido,log_id,user_id,student_name,turma,"
               "event_code,result,wa_status,note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               (ts, dev["id"], dev.get("nome", dev["id"]), dev.get("sentido", "entrada"), log_id, str(user_id),
                st.get("nome", ""), st.get("turma", ""), event_code, result, "", note))
    log.info("acesso #%s %s user=%s (%s)", aid, dev["id"], user_id, result)
    return aid


def _resolve(row):
    dev = _device(row["device_id"])
    cam = dev.get("camera_portao")
    win = float(settings.get("acesso").get("janela_camera_s", 6))
    t0, t1 = row["ts"] - 2, row["ts"] + win

    with _lock:
        turned = any(t0 <= t <= t1 for t in _turns[row["device_id"]])

    if not cam:
        note = "giro da catraca confirmado" if turned else "sem câmera configurada: validado só pela catraca"
        return _validate(row, crossings=None, note=note)

    from .video import camera_online
    if not camera_online(cam):
        if turned:
            return _validate(row, crossings=None, note="câmera offline; giro da catraca confirmado")
        if settings.get("acesso").get("exigir_camera", True):
            db.x("UPDATE access_events SET result='retido_sem_camera', note=? WHERE id=?",
                 ("câmera do portão offline: confirme na portaria", row["id"]))
            return
        return _validate(row, crossings=None, note="câmera offline: validado só pela catraca")

    with _lock:
        n_c = sum(1 for t, s in _crossings[cam] if t0 <= t <= t1 and s == row["sentido"])
    n_a = db.q("SELECT COUNT(*) n FROM access_events WHERE device_id=? AND ts BETWEEN ? AND ? "
               "AND event_code=7", (row["device_id"], t0, t1), one=True)["n"]

    if n_c == 0:
        db.x("UPDATE access_events SET result='sem_passagem', crossings=0, note=? WHERE id=?",
             ("reconhecido, mas ninguém cruzou a linha", row["id"]))
    elif n_c > max(n_a, 1):
        db.x("UPDATE access_events SET result='retido', crossings=?, note=? WHERE id=?",
             (n_c, f"{n_c} pessoas cruzaram para {n_a} reconhecimento(s)", row["id"]))
        from .video import WORKERS
        w = WORKERS.get(cam)
        alerts.raise_alert(cam, dev.get("nome", cam), "acesso_divergente",
                           {"acesso_id": row["id"], "pessoas": n_c, "reconhecimentos": n_a},
                           list(w.buffer) if w else None, cooldown=5, worker=w, t_event=row["ts"])
    else:
        _validate(row, crossings=n_c)


def _validate(row, crossings, note=""):
    db.x("UPDATE access_events SET result='validado', crossings=?, note=? WHERE id=?", (crossings, note, row["id"]))
    send_message(row["id"])


def send_message(access_id, force=False):
    row = db.q("SELECT * FROM access_events WHERE id=?", (access_id,), one=True)
    st = db.q("SELECT * FROM students WHERE user_id=?", (row["user_id"],), one=True)
    m = settings.get("mensageria")
    if row["sentido"] == "saida" and not m.get("avisar_saida", True) or \
            row["sentido"] != "saida" and not m.get("avisar_entrada", True):
        db.x("UPDATE access_events SET wa_status='nao_enviada', note=? WHERE id=?",
             ("aviso deste sentido desligado nas configurações", access_id))
        return
    if not st or not st.get("ativo", 1) or not notify.has_contact(st):
        db.x("UPDATE access_events SET result='sem_cadastro', wa_status='nao_enviada', note=? WHERE id=?",
             ("aluno sem contato no canal escolhido (WhatsApp/Telegram)", access_id))
        return
    if not force:
        dedup = float(settings.get("acesso").get("dedup_minutos", 10)) * 60
        prev = db.q("SELECT id FROM access_events WHERE user_id=? AND sentido=? AND id<>? AND ts>? "
                    "AND wa_status IN ('simulado','enviada','entregue','lida')",
                    (row["user_id"], row["sentido"], access_id, row["ts"] - dedup), one=True)
        if prev:
            db.x("UPDATE access_events SET result='duplicado', wa_status='nao_enviada' WHERE id=?", (access_id,))
            return
    status, detail = notify.family(st, row["sentido"], row["ts"], access_id)
    db.x("UPDATE access_events SET wa_status=?, wa_detail=? WHERE id=?", (status or "nao_enviada", detail, access_id))


def action(access_id, act):
    row = db.q("SELECT * FROM access_events WHERE id=?", (access_id,), one=True)
    if not row:
        return False
    if act == "liberar":
        db.x("UPDATE access_events SET result='liberado', note=COALESCE(note,'')||' · liberado pela portaria' "
             "WHERE id=?", (access_id,))
        send_message(access_id, force=True)
    elif act == "descartar":
        db.x("UPDATE access_events SET result='descartado' WHERE id=?", (access_id,))
    elif act == "reenviar":
        send_message(access_id, force=True)
    else:
        return False
    return True


def resolver_loop(stop: threading.Event):
    while not stop.wait(0.5):
        win = float(settings.get("acesso").get("janela_camera_s", 6))
        for row in db.q("SELECT * FROM access_events WHERE result='aguardando_camera' AND ts<?",
                        (time.time() - win,)):
            try:
                _resolve(row)
            except Exception as e:  # noqa: BLE001
                log.exception("erro ao resolver acesso #%s: %s", row["id"], e)
