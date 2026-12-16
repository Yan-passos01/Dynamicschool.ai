"""Criação de alertas (etapa 1), deduplicação, fusão vídeo+áudio, evidências e encaminhamento para a IA (etapa 2)."""
import json
import logging
import threading
import time
import wave

import cv2

from . import catalog, config, db, settings

log = logging.getLogger("alerts")

FUSION = {
    "briga": {"gritaria", "ameaca_verbal"}, "cerco": {"gritaria", "ameaca_verbal"},
    "perseguicao": {"gritaria", "ameaca_verbal"},
    "gritaria": {"briga", "cerco", "perseguicao"}, "ameaca_verbal": {"briga", "cerco", "perseguicao"},
}
FUSION_WINDOW_S = 15
_cooldown: dict = {}
_lock = threading.Lock()


def evid_dir():
    d = config.path(config.get("armazenamento", "evidencias_dir", default="data/evidencias"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _save_frames(alert_id, frames):
    if not frames:
        return []
    n = max(2, min(8, int(settings.get("ia").get("quadros", 6))))
    pick = frames if len(frames) <= n else [frames[round(i * (len(frames) - 1) / (n - 1))] for i in range(n)]
    names = []
    for i, fr in enumerate(pick):
        h, w = fr.shape[:2]
        if w > 1280:
            fr = cv2.resize(fr, (1280, int(h * 1280 / w)))
        name = f"alert_{alert_id}_{i}.jpg"
        cv2.imwrite(str(evid_dir() / name), fr, [cv2.IMWRITE_JPEG_QUALITY, 78])
        names.append(name)
    return names


def save_wav(alert_id, pcm_bytes, sr=16000):
    if not pcm_bytes:
        return None
    name = f"alert_{alert_id}.wav"
    with wave.open(str(evid_dir() / name), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm_bytes)
    return name


def raise_alert(cam_id, cam_name, type_, detail=None, frames=None, transcript=None,
                cooldown=None, audio=None, vlm_mode="off", worker=None, t_event=None):
    """Etapa 1 gera o alerta. Retorna o id (ou None se suprimido pelo intervalo mínimo)."""
    now = time.time()
    title, sev, source = catalog.info(type_)
    if cooldown is None:
        cooldown = catalog.BY_ID.get(type_, {}).get("cooldown", 60)
    with _lock:
        key = (cam_id, type_)
        if now - _cooldown.get(key, -1e9) < cooldown:
            return None
        _cooldown[key] = now

        partners = FUSION.get(type_)
        if partners:
            ph = ",".join("?" * len(partners))
            row = db.q(f"SELECT * FROM alerts WHERE camera_id=? AND type IN ({ph}) AND ts>? ORDER BY ts DESC LIMIT 1",
                       (cam_id, *partners, now - FUSION_WINDOW_S), one=True)
            if row:
                return _fuse(row, type_, detail, frames, transcript, audio, vlm_mode, worker)

        aid = db.x("INSERT INTO alerts (ts,camera_id,camera_name,type,title,severity,sources,stage,detail,transcript,"
                   "vlm_mode) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (now, cam_id, cam_name, type_, title, sev, source, "heuristica",
                    json.dumps(detail or {}, ensure_ascii=False), transcript, vlm_mode))
    ev = _save_frames(aid, frames)
    clip = save_wav(aid, audio)
    db.x("UPDATE alerts SET evidence=?, audio_clip=? WHERE id=?", (json.dumps(ev), clip, aid))
    if catalog.info(type_)[1] != "tecnica":
        from . import clips
        clips.request(aid, worker, t_event or now)
    log.info("ALERTA #%s %s [%s] %s (IA: %s)", aid, title, sev, cam_name, vlm_mode)

    from . import notify, vlm
    if vlm_mode == "auto" and vlm.submit(aid):
        # padrão: avisa a equipe na hora e a IA completa a mensagem depois; "apos_ia" espera a confirmação
        if settings.get("mensageria").get("equipe_quando", "na_hora") == "na_hora":
            notify.staff(aid)
    else:
        notify.staff(aid)
    return aid


def _fuse(row, type_, detail, frames, transcript, audio, vlm_mode, worker=None):
    old = json.loads(row["detail"] or "{}")
    old[f"fusao_{type_}"] = detail or {}
    old["fusao"] = (f"Severidade elevada para Crítica: vídeo e áudio indicaram o mesmo episódio "
                    f"em até {FUSION_WINDOW_S} s ({catalog.info(row['type'])[0]} + {catalog.info(type_)[0]}).")
    video_type = row["type"] if catalog.info(row["type"])[2] == "video" else type_
    title = catalog.info(video_type)[0] + " com áudio hostil"
    tr = row["transcript"] or transcript
    mode = "auto" if "auto" in (row["vlm_mode"], vlm_mode) else ("manual" if "manual" in (row["vlm_mode"], vlm_mode) else "off")
    db.x("UPDATE alerts SET severity='critica', sources='video+audio', title=?, detail=?, transcript=?, vlm_mode=? "
         "WHERE id=?", (title, json.dumps(old, ensure_ascii=False), tr, mode, row["id"]))
    if frames and not json.loads(row["evidence"] or "[]"):
        db.x("UPDATE alerts SET evidence=? WHERE id=?", (json.dumps(_save_frames(row["id"], frames)), row["id"]))
    if audio and not row["audio_clip"]:
        db.x("UPDATE alerts SET audio_clip=? WHERE id=?", (save_wav(row["id"], audio), row["id"]))
    if not row.get("video_clip") and not row.get("video_status"):
        from . import clips
        clips.request(row["id"], worker, row["ts"])
    log.info("FUSÃO no alerta #%s (%s + %s) -> crítica", row["id"], row["type"], type_)
    from . import notify, vlm
    if mode == "auto":
        vlm.submit(row["id"])     # reanalisa com vídeo + áudio (modelo omni)
    else:
        notify.staff(row["id"])
    return row["id"]


def retention_loop(stop: threading.Event):
    while not stop.wait(600):
        hours = float(settings.get("geral").get("retencao_horas", 72))
        limit = time.time() - hours * 3600
        for f in list(evid_dir().glob("alert_*")):
            if f.stat().st_mtime < limit:
                f.unlink(missing_ok=True)
