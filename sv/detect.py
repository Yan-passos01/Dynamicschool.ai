"""Detecção com alcance configurável por câmera.

Pessoas longe da câmera ficam pequenas na imagem. Para pegá-las:
  - analisar a imagem em resolução maior (imgsz), a partir de um quadro maior (largura de análise);
  - no modo Máximo, também analisar a imagem em 4 recortes com sobreposição (como uma lupa) e juntar os resultados.
Referência prática: pose confiável a partir de ~60-80 px de altura da pessoa; objeto pequeno (celular) ~20-30 px.
"""
import numpy as np

RANGES = {
    "normal": {"nome": "Normal (até ~8 m)", "largura": 960, "imgsz": 640, "tiles": 0},
    "alto": {"nome": "Alto (até ~12 m)", "largura": 1280, "imgsz": 960, "tiles": 0},
    "longe": {"nome": "Longa distância (até ~20 m)", "largura": 1920, "imgsz": 1280, "tiles": 0},
    "maximo": {"nome": "Máximo: imagem inteira + 4 recortes (até ~30 m)", "largura": 2560, "imgsz": 1280, "tiles": 2},
}


def profile(name):
    return RANGES.get(name or "normal", RANGES["normal"])


def _tiles(h, w, n, overlap=0.2):
    th, tw = int(h / n * (1 + overlap)), int(w / n * (1 + overlap))
    out = []
    for r in range(n):
        for c in range(n):
            y0 = min(int(r * h / n - (th - h / n) / 2), h - th) if r else 0
            x0 = min(int(c * w / n - (tw - w / n) / 2), w - tw) if c else 0
            y0, x0 = max(0, y0), max(0, x0)
            out.append((x0, y0, min(w, x0 + tw), min(h, y0 + th)))
    return out


def _nms(items, iou_thr=0.5, contain_thr=0.75):
    """items: lista de (box[x1,y1,x2,y2], score, extra). Remove duplicadas e caixas cortadas na borda dos recortes."""
    items = sorted(items, key=lambda x: -x[1])
    keep = []
    for b, s, e in items:
        a1 = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
        dup = False
        for kb, _, _ in keep:
            ix = max(0.0, min(b[2], kb[2]) - max(b[0], kb[0]))
            iy = max(0.0, min(b[3], kb[3]) - max(b[1], kb[1]))
            inter = ix * iy
            a2 = max(1e-6, (kb[2] - kb[0]) * (kb[3] - kb[1]))
            if inter / (a1 + a2 - inter) > iou_thr or inter / min(a1, a2) > contain_thr:
                dup = True
                break
        if not dup:
            keep.append((b, s, e))
    return keep


def _collect_pose(r, dx=0, dy=0):
    out = []
    if r.boxes is None or not len(r.boxes):
        return out
    xyxy = r.boxes.xyxy.cpu().numpy()
    conf = r.boxes.conf.cpu().numpy()
    kps = r.keypoints.data.cpu().numpy() if r.keypoints is not None else [None] * len(xyxy)
    for b, s, k in zip(xyxy, conf, kps):
        b = b + np.array([dx, dy, dx, dy])
        if k is not None:
            k = k.copy()
            k[:, 0] += dx
            k[:, 1] += dy
        out.append((b, float(s), k))
    return out


def _collect_obj(r, dx=0, dy=0):
    if r.boxes is None or not len(r.boxes):
        return []
    return [(b + np.array([dx, dy, dx, dy]), float(s), int(c)) for b, s, c in
            zip(r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy(), r.boxes.cls.cpu().numpy())]


def run(model, frames, prof, device, conf, classes, kind="pose"):
    """Roda o modelo nos quadros conforme o alcance. Retorna, por quadro, lista de (box, score, extra)."""
    collect = _collect_pose if kind == "pose" else _collect_obj
    if not prof["tiles"]:
        res = model.predict(frames, classes=classes, conf=conf, imgsz=prof["imgsz"], device=device, verbose=False)
        return [collect(r) for r in res]
    out = []
    for fr in frames:
        h, w = fr.shape[:2]
        boxes = _tiles(h, w, prof["tiles"])
        crops = [fr] + [fr[y0:y1, x0:x1] for x0, y0, x1, y1 in boxes]
        res = model.predict(crops, classes=classes, conf=conf, imgsz=prof["imgsz"], device=device, verbose=False)
        items = collect(res[0])
        for (x0, y0, _, _), r in zip(boxes, res[1:]):
            items += collect(r, x0, y0)
        out.append(_nms(items))
    return out


# ---------------------------------------------------------------------------
# Objetos: um adaptador comum para YOLO e RF-DETR + busca nas mãos
# ---------------------------------------------------------------------------
L_WRIST, R_WRIST = 9, 10


class YoloObjects:
    """Mesmo formato do RF-DETR: items(frames, conf, wanted) -> [(box, score, id_interno)] por imagem."""

    def __init__(self, path, device):
        from ultralytics import YOLO
        self.model = YOLO(path)
        self.device = device
        self.label = f"YOLO ({path}) · {device}"

    def items(self, frames, conf, wanted, imgsz=640):
        cls = sorted(c for c in wanted if c < 1000) if wanted else None
        res = self.model.predict(frames, classes=cls, conf=conf, imgsz=imgsz, device=self.device, verbose=False)
        return [_collect_obj(r) for r in res]


def nms_by_class(items, iou_thr=0.5, contain_thr=0.75):
    """NMS separado por classe (um celular dentro da caixa da pessoa não é duplicata)."""
    by = {}
    for it in items:
        by.setdefault(it[2], []).append(it)
    out = []
    for group in by.values():
        out += _nms(group, iou_thr, contain_thr)
    return out


def run_objects(det, frames, prof, conf, wanted):
    """Detector de objetos no quadro inteiro, com os recortes do modo Máximo."""
    imgsz = prof["imgsz"]
    if not prof["tiles"]:
        return [nms_by_class(x) for x in det.items(frames, conf, wanted, imgsz=imgsz)]
    out = []
    for fr in frames:
        h, w = fr.shape[:2]
        boxes = _tiles(h, w, prof["tiles"])
        crops = [fr] + [fr[y0:y1, x0:x1] for x0, y0, x1, y1 in boxes]
        res = det.items(crops, conf, wanted, imgsz=imgsz)
        items = list(res[0])
        for (x0, y0, _, _), r in zip(boxes, res[1:]):
            items += [(b + np.array([x0, y0, x0, y0]), s, c) for b, s, c in r]
        out.append(nms_by_class(items))
    return out


def hand_regions(pose_items, W, H, frac=0.30, min_px=40, max_regions=12):
    """Recortes quadrados em volta dos pulsos. Objeto na mão fica grande no recorte -> detector acha melhor."""
    regs = []
    for b, _, kp in pose_items:
        if kp is None:
            continue
        ph = max(float(b[3] - b[1]), 1.0)
        half = max(ph * frac, min_px / 2)
        for i in (L_WRIST, R_WRIST):
            if kp[i, 2] < 0.3:
                continue
            cx, cy = float(kp[i, 0]), float(kp[i, 1])
            x0, y0 = int(max(0, cx - half)), int(max(0, cy - half))
            x1, y1 = int(min(W, cx + half)), int(min(H, cy + half))
            if x1 - x0 >= min_px and y1 - y0 >= min_px:
                regs.append((x0, y0, x1, y1))
    merged = []
    for r in sorted(regs, key=lambda r: -(r[2] - r[0]) * (r[3] - r[1])):   # junta mãos coladas (as duas mãos da mesma pessoa)
        for k, m in enumerate(merged):
            if _iou(r, m) > 0.3:
                merged[k] = (min(r[0], m[0]), min(r[1], m[1]), max(r[2], m[2]), max(r[3], m[3]))
                break
        else:
            merged.append(r)
    return merged[:max_regions]


def run_hands(det, frames_regions, conf, wanted, imgsz=320):
    """frames_regions: [(frame, [regiões])]. Uma chamada só para todos os recortes. Retorna itens por quadro."""
    crops, owner = [], []
    for fi, (fr, regs) in enumerate(frames_regions):
        for (x0, y0, x1, y1) in regs:
            crops.append(fr[y0:y1, x0:x1])
            owner.append((fi, x0, y0))
    out = [[] for _ in frames_regions]
    if not crops:
        return out
    res = det.items(crops, conf, wanted, imgsz=imgsz)
    for (fi, x0, y0), items in zip(owner, res):
        out[fi] += [(b + np.array([x0, y0, x0, y0]), s, c) for b, s, c in items]
    return out


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0
