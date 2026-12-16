"""Vídeo do evento: guarda alguns segundos antes do alerta, espera alguns segundos depois e grava um MP4 (H.264 + AAC)
que toca direto no navegador. Os quadros ficam em JPEG na memória (leve: ~4 MB por câmera para 10 s a 10 qps)."""
import logging
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from collections import deque
from pathlib import Path

import cv2

from . import db, settings

log = logging.getLogger("clips")
_sem = threading.Semaphore(2)          # no máximo 2 gravações simultâneas (CPU do Mac)


def cfg():
    g = settings.get("geral")
    return {"on": bool(g.get("salvar_video", True)), "pre": float(g.get("video_pre_s", 8)),
            "pos": float(g.get("video_pos_s", 6)), "fps": float(g.get("video_fps", 10)),
            "w": int(g.get("video_largura", 640))}


class ClipBuffer:
    """Anel de quadros JPEG com horário, alimentado pela captura da câmera."""

    def __init__(self):
        c = cfg()
        self.fps, self.width = c["fps"], c["w"]
        self.frames = deque(maxlen=int(c["fps"] * (c["pre"] + c["pos"] + 4)))
        self._last = 0.0
        self._lock = threading.Lock()

    def push(self, t, frame):
        if t - self._last < 1.0 / self.fps:
            return
        self._last = t
        h, w = frame.shape[:2]
        if w > self.width:
            frame = cv2.resize(frame, (self.width, int(h * self.width / w) // 2 * 2))
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            with self._lock:
                self.frames.append((t, buf.tobytes()))

    def window(self, t0, t1):
        with self._lock:
            return [(t, b) for t, b in self.frames if t0 <= t <= t1]


def request(alert_id, worker, t_event):
    """Agenda a gravação do clipe do alerta (roda em segundo plano)."""
    c = cfg()
    if not c["on"] or worker is None or getattr(worker, "clipbuf", None) is None:
        return
    db.x("UPDATE alerts SET video_status='gravando' WHERE id=?", (alert_id,))
    threading.Thread(target=_record, args=(alert_id, worker, t_event, c), daemon=True).start()


def _record(alert_id, worker, t_event, c):
    time.sleep(c["pos"] + 0.5)
    frames = worker.clipbuf.window(t_event - c["pre"], t_event + c["pos"])
    if len(frames) < 4:
        db.x("UPDATE alerts SET video_status='sem_quadros' WHERE id=?", (alert_id,))
        return
    dur = max(frames[-1][0] - frames[0][0], 0.5)
    fps = max(1.0, (len(frames) - 1) / dur)
    audio = None
    if getattr(worker, "audio", None):
        lag = time.time() - frames[-1][0]                     # áudio gravado depois do último quadro
        raw = worker.audio.clip(seconds=dur + lag) or b""
        cut = int(lag * 16000) * 2
        audio = (raw[:-cut] if cut and len(raw) > cut else raw) or None
    from .alerts import evid_dir
    out = evid_dir() / f"alert_{alert_id}.mp4"
    with _sem:
        ok, err = _encode(frames, fps, audio, out)
    if ok:
        db.x("UPDATE alerts SET video_clip=?, video_status='pronto' WHERE id=?", (out.name, alert_id))
        log.info("vídeo do alerta #%s salvo (%.1f s, %d quadros%s)", alert_id, dur, len(frames), ", com áudio" if audio else "")
    else:
        db.x("UPDATE alerts SET video_status='erro' WHERE id=?", (alert_id,))
        log.warning("vídeo do alerta #%s falhou: %s", alert_id, err)


def _encode(frames, fps, audio, out: Path):
    if not shutil.which("ffmpeg"):
        return _encode_cv2(frames, fps, out)
    with tempfile.TemporaryDirectory() as td:
        cmd = ["ffmpeg", "-y", "-nostdin", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg",
               "-framerate", f"{fps:.3f}", "-i", "-"]
        if audio:
            wav = Path(td) / "a.wav"
            with wave.open(str(wav), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(audio)
            cmd += ["-i", str(wav)]
        cmd += ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        if audio:
            cmd += ["-c:a", "aac", "-b:a", "64k", "-shortest"]
        cmd += [str(out)]
        try:
            p = subprocess.run(cmd, input=b"".join(b for _, b in frames), capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            return False, "tempo esgotado no ffmpeg"
        if p.returncode != 0:
            return False, p.stderr.decode(errors="ignore")[-300:]
    return out.exists() and out.stat().st_size > 0, ""


def _encode_cv2(frames, fps, out):
    import numpy as np
    first = cv2.imdecode(np.frombuffer(frames[0][1], np.uint8), cv2.IMREAD_COLOR)
    h, w = first.shape[:2]
    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"avc1"), fps, (w, h))
    for _, b in frames:
        vw.write(cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR))
    vw.release()
    return out.exists() and out.stat().st_size > 0, "sem ffmpeg"
