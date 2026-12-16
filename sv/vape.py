"""Vape / cigarro eletrônico.

Duas peças, ambas rodando só nos recortes ampliados em volta das mãos (onde o vape aparece):

1. VapeDetector: detector de vocabulário aberto (YOLOE-26). Procura "vape", "cigarro eletrônico"...
   pelo texto, sem precisar de treino. Junto vão classes "distratoras" (caneta, batom, pen drive,
   isqueiro...) para que objetos parecidos caiam nelas e não em "vape". Quando houver um modelo
   treinado com imagens reais de vape (RF-DETR), ele substitui este.

2. HandShape: pontos dos dedos (MediaPipe Hand Landmarker) para saber se a mão está fechada /
   em pinça (segurando algo) ou aberta. Mão aberta no rosto (bocejo, coçar) não conta como tragada.

Os dois são opcionais: se faltar a biblioteca ou o modelo, o analítico continua só com o gesto.
"""
import logging
import math
import platform
import threading
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("vape")

VAPE_ID = 1001
PROMPTS_PADRAO = "vape, electronic cigarette, vape pen, e-cigarette, pod vape, disposable vape"
DISTRATORES = ["pen", "marker", "lipstick", "lip balm", "usb flash drive", "lighter", "cell phone",
               "bottle", "spoon", "fork", "pencil", "remote control"]
HAND_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
                  "hand_landmarker/float16/latest/hand_landmarker.task")
MODELS_DIR = Path(__file__).resolve().parent.parent / "modelos"


def _device(dev="auto"):
    if dev and dev != "auto":
        return dev
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
        if platform.system() == "Darwin" and torch.backends.mps.is_available():
            return "mps"
    except Exception:  # noqa: BLE001
        pass
    return "cpu"


class VapeDetector:
    """YOLOE-26 com texto. items(crops, conf) -> [(box, score, VAPE_ID)] por recorte."""

    def __init__(self, prompts=PROMPTS_PADRAO, modelo="yoloe-26s-seg.pt", device="auto"):
        from ultralytics import YOLOE
        self.vape_names = [p.strip() for p in str(prompts or PROMPTS_PADRAO).split(",") if p.strip()]
        self.names = self.vape_names + [d for d in DISTRATORES if d not in self.vape_names]
        self.model = YOLOE(modelo)
        self.model.set_classes(self.names, self.model.get_text_pe(self.names))
        self.device = _device(device)
        self.label = f"YOLOE-26 por texto ({len(self.vape_names)} nomes de vape) · {self.device}"
        log.info("detector de vape pronto: %s", self.label)

    def items(self, crops, conf=0.25, imgsz=320):
        if not crops:
            return []
        try:
            res = self.model.predict(crops, conf=min(conf, 0.15), imgsz=imgsz, device=self.device, verbose=False)
        except Exception as e:  # noqa: BLE001
            if self.device != "cpu":
                log.warning("YOLOE falhou em %s (%s); usando CPU", self.device, e)
                self.device = "cpu"
                res = self.model.predict(crops, conf=min(conf, 0.15), imgsz=imgsz, device="cpu", verbose=False)
            else:
                raise
        out = []
        nv = len(self.vape_names)
        for r in res:
            items = []
            b = r.boxes
            if b is not None and len(b):
                for xyxy, s, c in zip(b.xyxy.cpu().numpy(), b.conf.cpu().numpy(), b.cls.cpu().numpy().astype(int)):
                    if c < nv and float(s) >= conf:            # só os nomes de vape viram alerta
                        items.append((xyxy.astype(float), float(s), VAPE_ID))
            out.append(items)
        return out


# ---------------------------------------------------------------------------
# Forma da mão
# ---------------------------------------------------------------------------
WRIST = 0
DEDOS = {"indicador": (5, 6, 8), "medio": (9, 10, 12), "anelar": (13, 14, 16), "minimo": (17, 18, 20)}


def mao_fechada(lm):
    """lm: 21 pontos (x, y) da mão. Retorna ('fechada'|'aberta', dedos_dobrados).
    Dedo dobrado = ponta mais perto do pulso que a articulação do meio (PIP).
    Segurar vape (punho ou pinça) dobra 2 ou mais dedos; mão aberta dobra 0 ou 1."""
    w = lm[WRIST]
    dobrados = 0
    for mcp, pip, tip in DEDOS.values():
        if math.dist(lm[tip], w) < math.dist(lm[pip], w) * 1.05:
            dobrados += 1
    return ("fechada" if dobrados >= 2 else "aberta"), dobrados


class HandShape:
    def __init__(self, model_path=None):
        import mediapipe as mp
        from mediapipe.tasks import python as mpt
        from mediapipe.tasks.python import vision
        path = Path(model_path) if model_path else MODELS_DIR / "hand_landmarker.task"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            import requests
            log.info("baixando o modelo de mãos (MediaPipe)...")
            r = requests.get(HAND_MODEL_URL, timeout=60)
            r.raise_for_status()
            path.write_bytes(r.content)
        opts = vision.HandLandmarkerOptions(base_options=mpt.BaseOptions(model_asset_path=str(path)), num_hands=2,
                                            min_hand_detection_confidence=0.3, min_hand_presence_confidence=0.3,
                                            running_mode=vision.RunningMode.IMAGE)
        self.mp = mp
        self.det = vision.HandLandmarker.create_from_options(opts)
        self.lock = threading.Lock()
        self.label = "MediaPipe mãos"

    def maos(self, crop_bgr, x0, y0):
        """Mãos dentro de um recorte. Retorna [(cx, cy, estado, dedos_dobrados)] em coordenadas do quadro."""
        h, w = crop_bgr.shape[:2]
        if h < 24 or w < 24:
            return []
        s = 256 / max(h, w) if max(h, w) < 256 else 1.0           # mão pequena: amplia antes
        img = cv2.resize(crop_bgr, (int(w * s), int(h * s))) if s != 1.0 else crop_bgr
        rgb = np.ascontiguousarray(img[:, :, ::-1])
        with self.lock:
            res = self.det.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb))
        out = []
        H, W = img.shape[:2]
        for hand in res.hand_landmarks or []:
            lm = [(p.x * W / s + x0, p.y * H / s + y0) for p in hand]
            estado, n = mao_fechada(lm)
            cx = sum(p[0] for p in lm) / len(lm)
            cy = sum(p[1] for p in lm) / len(lm)
            out.append((cx, cy, estado, n))
        return out
