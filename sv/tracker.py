"""Tracker leve por câmera (IoU + distância de centro). Um por câmera, para o modelo poder ser compartilhado."""
import math


def _iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    if inter <= 0:
        return 0.0
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


class Tracker:
    def __init__(self, max_age=1.5, min_score=0.15):
        self.tracks = {}      # id -> {"box":..., "t":...}
        self.next_id = 1
        self.max_age = max_age
        self.min_score = min_score

    def update(self, boxes, now):
        cand = []
        for i, b in enumerate(boxes):
            cb = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            h = max(b[3] - b[1], 1.0)
            for tid, tr in self.tracks.items():
                tb = tr["box"]
                s = _iou(b, tb)
                if s < 0.1:   # pessoa rápida a poucos fps: usa distância de centro
                    d = math.dist(cb, ((tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2)) / h
                    s = max(s, 0.3 * (1 - d / 0.8)) if d < 0.8 else s
                if s >= self.min_score:
                    cand.append((s, i, tid))
        cand.sort(reverse=True)
        ids = [None] * len(boxes)
        used = set()
        for s, i, tid in cand:
            if ids[i] is None and tid not in used:
                ids[i] = tid
                used.add(tid)
        for i in range(len(boxes)):
            if ids[i] is None:
                ids[i] = self.next_id
                self.next_id += 1
        for i, tid in enumerate(ids):
            self.tracks[tid] = {"box": boxes[i], "t": now}
        for tid in [t for t, tr in self.tracks.items() if now - tr["t"] > self.max_age]:
            del self.tracks[tid]
        return ids
