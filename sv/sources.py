"""Fontes de vídeo/áudio: câmera IP (RTSP), arquivo de vídeo ou webcam + microfone do Mac.

Webcam do Mac é cadastrada como:  webcam:<índice do vídeo>?mic=<índice do microfone>
  webcam:0?mic=0   câmera FaceTime + microfone interno (o mais comum)
  webcam:0         só vídeo, sem microfone
"""
import platform
import re
import subprocess

IS_MAC = platform.system() == "Darwin"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def is_image(src):
    from pathlib import Path
    p = parse(src)
    return p["kind"] == "file" and Path(p["path"]).suffix.lower() in IMAGE_EXT


class ImageCap:
    """Imagem parada como se fosse uma câmera: devolve a mesma foto a cada leitura (para testar analíticos)."""

    def __init__(self, path):
        import cv2
        self.img = cv2.imread(str(path))

    def isOpened(self):
        return self.img is not None

    def read(self):
        return (True, self.img.copy()) if self.img is not None else (False, None)

    def grab(self):
        return self.img is not None

    def get(self, prop):
        return 10.0

    def set(self, *a):
        return True

    def release(self):
        pass


def parse(src):
    s = str(src or "").strip()
    if s.startswith("webcam:"):
        m = re.match(r"webcam:(\d+)(?:\?mic=(\d+|none))?", s)
        v = int(m.group(1)) if m else 0
        mic = m.group(2) if m and m.group(2) not in (None, "none") else None
        return {"kind": "webcam", "video": v, "mic": int(mic) if mic is not None else None}
    if "://" in s:
        return {"kind": "rtsp" if s.startswith("rtsp") else "url", "url": s}
    return {"kind": "file", "path": s}


def has_audio_input(src):
    p = parse(src)
    if is_image(src):
        return False
    return p["kind"] != "webcam" or p["mic"] is not None


def open_video(src, path_resolver=None):
    """cv2.VideoCapture para a fonte (abre webcam pelo AVFoundation no Mac)."""
    import cv2
    p = parse(src)
    if p["kind"] == "webcam":
        cap = cv2.VideoCapture(p["video"], cv2.CAP_AVFOUNDATION) if IS_MAC else cv2.VideoCapture(p["video"])
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            cap.set(cv2.CAP_PROP_FPS, 30)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)      # sempre o quadro mais novo (sem fila acumulando)
        return cap
    target = path_resolver(p["path"]) if p["kind"] == "file" and path_resolver else src
    if is_image(src):
        return ImageCap(target)
    return cv2.VideoCapture(str(target), cv2.CAP_FFMPEG)


def ffmpeg_audio_input(src, path_resolver=None):
    """Argumentos de entrada do ffmpeg para ler o áudio da fonte."""
    p = parse(src)
    if p["kind"] == "webcam":
        if p["mic"] is None:
            return None
        if IS_MAC:
            return ["-f", "avfoundation", "-i", f":{p['mic']}"]
        return ["-f", "pulse", "-i", "default"]          # Linux (testes)
    if p["kind"] == "rtsp":
        return ["-rtsp_transport", "tcp", "-i", src]
    if p["kind"] == "file":
        if is_image(src):
            return None
        path = str(path_resolver(p["path"])) if path_resolver else p["path"]
        return ["-re", "-stream_loop", "-1", "-i", path]
    return ["-i", src]


def list_av_devices(mostrar_todos=False):
    """Lista câmeras e microfones do Mac (ffmpeg avfoundation)."""
    if not IS_MAC:
        return {"video": [{"index": 0, "nome": "Câmera 0", "tipo": "integrada"}], "audio": [{"index": 0, "nome": "Microfone 0", "tipo": "integrada"}], "ocultos": 0,
                "aviso": "Listagem de dispositivos só funciona no Mac."}
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                             capture_output=True, text=True, timeout=10).stderr
    except Exception as e:  # noqa: BLE001
        return {"video": [], "audio": [], "aviso": f"ffmpeg indisponível: {e}"}
    return parse_device_list(out, mostrar_todos)


# Dispositivos que não são câmera/microfone físico: captura de tela, câmeras virtuais e áudio virtual
_VIRTUAL = ("capture screen", "captura de tela", "obs ", "obs-", "virtual", "zoom", "teams", "snap camera", "mmhmm",
            "camo", "ndi", "manycam", "xsplit", "epoccam", "blackhole", "loopback", "soundflower", "aggregate",
            "agregad", "multi-output", "teams audio", "zoomaudio", "krisp", "descript", "elgato virtual", "screen")
_DESK = ("desk view", "visão de mesa", "vista de mesa")


def classify_device(nome, kind):
    n = nome.lower()
    if any(k in n for k in _DESK) or any(k in n for k in _VIRTUAL):
        return "oculto"
    if "iphone" in n or "ipad" in n or "continuity" in n:
        return "iphone"
    if any(k in n for k in ("facetime", "macbook", "built-in", "builtin", "integrad", "embutid", "imac", "studio display", "mac mini", "mac studio", "isight")):
        return "integrada"
    return "externa"


def parse_device_list(text, mostrar_todos=False):
    """Câmeras e microfones físicos do Mac. Esconde tela, câmeras virtuais, Visão de Mesa e áudio virtual.
    A câmera/microfone do próprio Mac vem primeiro."""
    res, cur = {"video": [], "audio": []}, None
    ocultos = 0
    for line in text.splitlines():
        if "video devices" in line.lower():
            cur = "video"
            continue
        if "audio devices" in line.lower():
            cur = "audio"
            continue
        m = re.search(r"\]\s+\[(\d+)\]\s+(.+)$", line) or re.search(r"\[(\d+)\]\s+(.+)$", line)
        if cur and m:
            nome = m.group(2).strip()
            tipo = classify_device(nome, cur)
            if tipo == "oculto" and not mostrar_todos:
                ocultos += 1
                continue
            res[cur].append({"index": int(m.group(1)), "nome": nome, "tipo": tipo})
    ordem = {"integrada": 0, "externa": 1, "iphone": 2, "oculto": 3}
    for k in res:
        res[k].sort(key=lambda d: (ordem.get(d["tipo"], 9), d["index"]))
    res["ocultos"] = ocultos
    return res
