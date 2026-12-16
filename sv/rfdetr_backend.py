"""RF-DETR: especialista em objetos (celular, faca, tesoura, taco; vape e cigarro com modelo treinado)
e, opcionalmente, em pessoas para contagem/portão. O YOLO26 continua com pessoas + esqueleto (pose).

Modelo pronto (COCO) baixa sozinho no primeiro uso. Modelo treinado com imagens da escola:
informe o arquivo .pth e a lista de classes em Sistema › Desempenho da análise.
"""
import logging
import platform

import numpy as np

log = logging.getLogger("rfdetr")

# nomes de classe -> id interno usado pelas heurísticas (ids do COCO-80 do YOLO + extras)
INTERNAL = {
    "person": 0, "pessoa": 0,
    "cell phone": 67, "celular": 67, "phone": 67, "smartphone": 67,
    "knife": 43, "faca": 43,
    "scissors": 76, "tesoura": 76,
    "baseball bat": 34, "taco": 34, "bastao": 34, "bastão": 34,
    "vape": 1001, "e-cigarette": 1001, "cigarro eletronico": 1001, "cigarro eletrônico": 1001, "pod": 1001,
    "cigarette": 1002, "cigarro": 1002,
    # coisas que se leva à boca sem ser vape (para não virar falso alerta de vape)
    "bottle": 39, "wine glass": 40, "cup": 41, "fork": 42, "spoon": 44, "banana": 46, "apple": 47,
    "sandwich": 48, "orange": 49, "hot dog": 52, "pizza": 53, "donut": 54, "cake": 55, "toothbrush": 79,
}
SIZES = ("nano", "small", "medium", "large")


class RFDETRDetector:
    def __init__(self, size="small", weights="", classes="", device="auto"):
        import rfdetr
        cls = {"nano": rfdetr.RFDETRNano, "small": rfdetr.RFDETRSmall, "medium": rfdetr.RFDETRMedium,
               "large": rfdetr.RFDETRLarge}.get(size, rfdetr.RFDETRSmall)
        self.custom = [c.strip() for c in str(classes or "").split(",") if c.strip()]
        self.kw = {}
        if weights:
            self.kw["pretrain_weights"] = weights
            if self.custom:
                self.kw["num_classes"] = len(self.custom)
        self.cls = cls
        self.size = size
        self.device = self._pick(device)
        self.model = self._build(self.device)
        self.names = self._names()
        self.label = f"RF-DETR {size}{' (treinado)' if weights else ''} · {self.device}"
        log.info("objetos com %s", self.label)

    @staticmethod
    def _pick(device):
        if device and device != "auto":
            return device
        try:
            import torch
            if torch.cuda.is_available():
                return "cuda"
            if platform.system() == "Darwin" and torch.backends.mps.is_available():
                return "mps"
        except Exception:  # noqa: BLE001
            pass
        return "cpu"

    def _build(self, device):
        return self.cls(device=device, **self.kw)

    def _names(self):
        """Nomes das classes por class_id.
        Modelo pronto (COCO): o class_id é o ID de categoria do COCO (1 a 90, com buracos), NÃO a posição na
        lista de 80 nomes. Usar a lista de 80 trocava as classes (faca virava "laranja") e nada era detectado.
        Modelo treinado: class_id é a posição (0, 1, 2...) na lista de classes do treino."""
        if self.custom:
            return dict(enumerate(self.custom))
        if not self.kw.get("pretrain_weights"):
            try:
                from rfdetr.assets.coco_classes import COCO_CLASSES
            except ImportError:
                from rfdetr.utilities.class_names import COCO_CLASSES
            return dict(COCO_CLASSES)
        n = getattr(self.model, "class_names", None)
        if isinstance(n, dict) and n:
            return n
        if isinstance(n, (list, tuple)) and n:
            return dict(enumerate(n))
        return {}

    def _id(self, class_id, class_name=None):
        name = str(class_name or self.names.get(int(class_id), "")).strip().lower()
        return INTERNAL.get(name)

    def items(self, frames_bgr, conf, wanted, imgsz=None):  # imgsz: o RF-DETR usa a resolução própria
        """Uma lista de (box[x1,y1,x2,y2], score, id_interno) por imagem."""
        rgb = [np.ascontiguousarray(f[:, :, ::-1]) for f in frames_bgr]
        try:
            out = self.model.predict(rgb if len(rgb) > 1 else rgb[0], threshold=conf)
        except Exception as e:  # noqa: BLE001
            if self.device != "cpu":                               # algumas operações não existem no MPS
                log.warning("RF-DETR falhou em %s (%s); usando CPU", self.device, e)
                self.device = "cpu"
                self.model = self._build("cpu")
                self.label = f"RF-DETR {self.size} · cpu"
                out = self.model.predict(rgb if len(rgb) > 1 else rgb[0], threshold=conf)
            else:
                raise
        outs = out if isinstance(out, list) else [out]
        res = []
        for d in outs:
            items = []
            if d is not None and len(d):
                cn = (getattr(d, "data", None) or {}).get("class_name")      # nome que o próprio RF-DETR já resolveu
                for k, (b, s, c) in enumerate(zip(d.xyxy, d.confidence, d.class_id)):
                    iid = self._id(c, cn[k] if cn is not None and len(cn) > k else None)
                    if iid is not None and (not wanted or iid in wanted):
                        items.append((np.asarray(b, dtype=float), float(s), iid))
            res.append(items)
        return res
