"""Teste offline das heurísticas e da fusão vídeo+áudio com tracks sintéticos (sem câmera, sem modelo).

  python tools/teste_heuristicas.py
"""
import sys
import tempfile
from collections import defaultdict, deque
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sv import config, db  # noqa: E402
from sv.heuristics import Heuristics  # noqa: E402

config.load()
from sv import catalog  # noqa: E402
FPS = 8


def P(aid, **over):
    d = {p["k"]: p["padrao"] for p in catalog.BY_ID[aid]["params"]}
    d.update(over)
    return d


def kp_person(cx, top, h, lying=False, wrist_dx=0.0):
    """17 keypoints COCO simplificados."""
    kp = np.zeros((17, 3), np.float32)
    kp[:, 2] = 0.9
    if lying:      # tronco horizontal
        kp[5] = kp[6] = (cx - h * 0.3, top + h * 0.5, 0.9)
        kp[11] = kp[12] = (cx + h * 0.2, top + h * 0.5, 0.9)
    else:
        kp[5] = kp[6] = (cx, top + h * 0.2, 0.9)
        kp[11] = kp[12] = (cx, top + h * 0.55, 0.9)
    kp[9] = (cx + wrist_dx, top + h * 0.4, 0.9)
    kp[10] = (cx - wrist_dx, top + h * 0.4, 0.9)
    return kp


def rec(t, cx, top, h, w=None, **k):
    w = w or h * 0.4
    if k.get("lying"):
        w, h2 = h, h * 0.35
    else:
        h2 = h
    box = (cx - w / 2, top, cx + w / 2, top + h2)
    return {"t": t, "box": box, "c": (cx, top + h2 / 2), "feet": (cx, top + h2), "h": h2,
            "kp": kp_person(cx, top, h, k.get("lying", False), k.get("wrist_dx", 0))}


def check(name, cond):
    print(("OK   " if cond else "FALHA"), name)
    return cond


ok = True
geo = {"linha": {"p1": [0.5, 0], "p2": [0.5, 1], "entrada": "direita"},
       "zonas": [{"nome": "Saída", "tipo": "saida", "poligono": [[0, 0], [0.3, 0], [0.3, 1], [0, 1]], "duracao_s": 1}]}

# --- queda: em pé 3 s, depois deitado 1,5 s
h = Heuristics(geo, FPS)
hist = defaultdict(lambda: deque(maxlen=FPS * 6))
fired = []
for i in range(int(FPS * 4.5)):
    t = i / FPS
    hist[1].append(rec(t, 300, 200, 200, lying=t > 3.0))
    fired += h.falls(hist, t, P('queda'))
ok &= check("queda detectada depois de estar em pé", len(fired) == 1)

h = Heuristics(geo, FPS)
hist = defaultdict(lambda: deque(maxlen=FPS * 6))
fired = []
for i in range(FPS * 4):
    t = i / FPS
    hist[1].append(rec(t, 300, 200, 200, lying=True))   # já estava deitado: não é queda
    fired += h.falls(hist, t, P('queda'))
ok &= check("pessoa já deitada não vira queda", len(fired) == 0)

# --- briga: duas pessoas próximas com braços rápidos
h = Heuristics(geo, FPS)
hist = defaultdict(lambda: deque(maxlen=FPS * 6))
fired = []
for i in range(FPS * 3):
    t = i / FPS
    dx = 60 if i % 2 else -60
    hist[1].append(rec(t, 300, 200, 200, wrist_dx=dx))
    hist[2].append(rec(t, 400, 200, 200, wrist_dx=-dx))
    fired += h.fights(hist, t, P('briga'))
ok &= check("briga: proximidade + movimento brusco", len(fired) >= 1)

h = Heuristics(geo, FPS)
hist = defaultdict(lambda: deque(maxlen=FPS * 6))
fired = []
for i in range(FPS * 3):
    t = i / FPS
    hist[1].append(rec(t, 300, 200, 200))
    hist[2].append(rec(t, 400, 200, 200))
    fired += h.fights(hist, t, P('briga'))
ok &= check("conversa parada não vira briga", len(fired) == 0)

# --- linha virtual: atravessa da esquerda para a direita (entrada)
h = Heuristics(geo, FPS)
hist = defaultdict(lambda: deque(maxlen=FPS * 6))
cross = []
for i in range(FPS * 2):
    t = i / FPS
    hist[7].append(rec(t, 500 + i * 20, 200, 200))
    cross += h.crossings(hist, t, 1280, 720)
ok &= check("linha: 1 passagem de entrada", [c["sentido"] for c in cross] == ["entrada"])

# --- perseguição: duas pessoas correndo na mesma direção, próximas
h = Heuristics(geo, FPS)
hist = defaultdict(lambda: deque(maxlen=FPS * 6))
fired = []
for i in range(FPS * 3):
    t = i / FPS
    hist[1].append(rec(t, 100 + i * 60, 200, 200))
    hist[2].append(rec(t, 0 + i * 60, 200, 200))
    fired += h.chases(hist, t, P("perseguicao"))
ok &= check("perseguição: mesma direção, rápido e perto", len(fired) == 1)

# --- pessoa sozinha na zona de saída
h = Heuristics(geo, FPS)
hist = defaultdict(lambda: deque(maxlen=FPS * 6))
fired = []
for i in range(FPS * 2):
    t = i / FPS
    hist[1].append(rec(t, 150, 300, 200))
    hist[2].append(rec(t, 1100, 300, 200))
    fired += h.exit_alone(hist, t, P("saida_desacompanhada"), 1280, 720)
ok &= check("saída: pessoa sozinha na zona", len(fired) == 1)

# --- objeto perigoso: 2 de 4 quadros
h = Heuristics(geo, FPS)
res = [h.dangerous(o, P("objeto_perigoso")) for o in ([], [(43, [0, 0, 9, 9], 0.6)], [], [(43, [0, 0, 9, 9], 0.5)])]
ok &= check("objeto perigoso em 2 de 4 quadros", res[-1] is not None and res[-1]["objetos"] == ["faca"])

# --- faca na mão com confiança baixa (22%) também dispara; solta com 22% não
import numpy as _np
from collections import defaultdict as _dd, deque as _dq
def _pessoa(t, punho, nariz=(320, 120), kpconf=0.9):
    kp = _np.zeros((17, 3)); kp[0] = [*nariz, 0.9]; kp[5] = [260, 220, 0.9]; kp[6] = [380, 220, 0.9]
    kp[7] = [240, 320, 0.9]; kp[8] = [400, 320, 0.9]; kp[9] = [*punho, kpconf]; kp[10] = [420, 420, 0.9]
    return {"t": t, "box": (200, 60, 440, 480), "c": (320, 270), "feet": (320, 480), "h": 420, "kp": kp}
hh = _dd(_dq); h = Heuristics(geo, FPS); rr = []
for i in range(3):
    hh[1].append(_pessoa(100 + i * 0.25, (250, 400)))
    rr.append(h.dangerous([(43, [235, 330, 265, 420], 0.22)], {"conf_min": 0.30, "conf_na_mao": 0.18, "quadros_min": 2}, hh, 100 + i * 0.25))
r = next((x for x in rr if x), None)
ok &= check("faca na mão com 22% dispara", r is not None and r["na_mao"])
h = Heuristics(geo, FPS)
rs = [h.dangerous([(43, [10, 10, 40, 40], 0.22)], {"conf_min": 0.30, "conf_na_mao": 0.18, "quadros_min": 2}, hh, 100.5) for _ in range(4)]
ok &= check("faca solta com 22% não dispara", all(x is None for x in rs))

# --- vape: mão vai à boca 3 vezes, mesmo com o pulso meio escondido (confiança 0,2)
h = Heuristics(geo, FPS); hh = _dd(_dq); fired = []; t = 200.0
for vez in range(3):
    for k in range(8):       # 2 s com a mão na boca
        t += 0.25; hh[1].append(_pessoa(t, (325, 140), kpconf=0.2)); fired += h.smoking(hh, t, {"vezes": 3, "janela_s": 60, "distancia_rel": 0.95, "tempo_na_boca_s": 1.2})
    for k in range(8):       # 2 s com a mão abaixada
        t += 0.25; hh[1].append(_pessoa(t, (250, 420))); fired += h.smoking(hh, t, {"vezes": 3, "janela_s": 60, "distancia_rel": 0.95, "tempo_na_boca_s": 1.2})
ok &= check("vape: 3 vezes mão na boca (pulso escondido) dispara", len(fired) == 1)
h = Heuristics(geo, FPS); hh = _dd(_dq); fired = []; t = 300.0
for k in range(40):
    t += 0.25; hh[1].append(_pessoa(t, (250, 420))); fired += h.smoking(hh, t, {"vezes": 3, "janela_s": 60, "distancia_rel": 0.95, "tempo_na_boca_s": 1.2})
ok &= check("vape: mão parada embaixo não dispara", not fired)

PV = {"vezes": 3, "janela_s": 60, "distancia_rel": 0.95, "tempo_na_boca_s": 1.2}
# mão passa rápido pela boca (0,5 s) 5 vezes: não é tragada
h = Heuristics(geo, FPS); hh = _dd(_dq); fired = []; t = 400.0
for vez in range(5):
    for k in range(2):
        t += 0.25; hh[1].append(_pessoa(t, (325, 140))); fired += h.smoking(hh, t, PV)
    for k in range(6):
        t += 0.25; hh[1].append(_pessoa(t, (250, 420))); fired += h.smoking(hh, t, PV)
ok &= check("vape: mão passando rápido pela boca não dispara", not fired)
# faca na mão perto do rosto 3 vezes: não é vape
h = Heuristics(geo, FPS); hh = _dd(_dq); fired = []; t = 500.0
faca = [(43, [310, 100, 345, 200], 0.3)]
for vez in range(3):
    for k in range(8):
        t += 0.25; hh[1].append(_pessoa(t, (325, 140))); fired += h.smoking(hh, t, PV, faca)
    for k in range(8):
        t += 0.25; hh[1].append(_pessoa(t, (250, 420))); fired += h.smoking(hh, t, PV, [(43, [235, 380, 265, 460], 0.3)])
ok &= check("faca na mão perto do rosto não vira vape", not fired)

# --- vape v2: objeto, mão fechada x aberta, garrafa
from sv.vape import mao_fechada
def _mao(fechada):
    w = (0.0, 0.0); lm = [w] + [(0, 0)] * 20
    for mcp, pip, tip in ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20)):
        lm[mcp] = (0, -30); lm[pip] = (0, -50); lm[tip] = (0, -35) if fechada else (0, -80)
    return lm
ok &= check("mão fechada reconhecida pelos dedos", mao_fechada(_mao(True))[0] == "fechada" and mao_fechada(_mao(False))[0] == "aberta")
P2 = {"vezes": 2, "janela_s": 60, "distancia_rel": 0.95, "tempo_na_boca_s": 1.0, "vape_segundos": 1.0, "exigir_mao_fechada": 1}
def _rodar(passos, objs=None, maos=None, na_boca=8, fora=8, vezes=2):
    h = Heuristics(geo, FPS); hh = _dd(_dq); fired = []; t = 600.0
    for _ in range(vezes):
        for k in range(na_boca):
            t += 0.25; hh[1].append(_pessoa(t, (325, 140))); fired += h.smoking(hh, t, P2, objs, maos)
        for k in range(fora):
            t += 0.25; hh[1].append(_pessoa(t, (250, 420))); fired += h.smoking(hh, t, P2, [], maos)
    return fired
ok &= check("vape: mão fechada 2x por 2 s dispara", len(_rodar(None, maos=[(325, 150, "fechada", 3)])) == 1)
ok &= check("vape: mão ABERTA no rosto não dispara", not _rodar(None, maos=[(325, 150, "aberta", 0)]))
ok &= check("vape: garrafa na mão não dispara", not _rodar(None, objs=[(39, [310, 100, 345, 200], 0.5)]))
f = _rodar(None, objs=[(1001, [315, 120, 335, 160], 0.3)], vezes=1)
ok &= check("vape: objeto vape na boca por 1 s dispara na hora", len(f) == 1 and f[0].get("objeto") == "vape")

# --- celular: 3 s com falhas de detecção no meio dispara; depois dispara de novo (sem trava de 15 min)
h = Heuristics(geo, FPS); hh = _dd(_dq); res = []; t = 700.0
for i in range(40):                        # 10 s, celular some 1 quadro a cada 4
    t += 0.25; hh[1].append({"t": t, "box": (200, 60, 440, 480), "c": (320, 270), "feet": (320, 480), "h": 420, "kp": None})
    objs = [] if i % 4 == 3 else [(67, [300, 150, 360, 260], 0.95)]
    res.append(h.phones(hh, t, objs, {"duracao_s": 3, "min_pessoas": 1}))
n = sum(1 for r in res if r)
ok &= check(f"celular 95% sem esqueleto dispara em 3 s, mesmo com falhas ({n} vezes em 10 s)", n >= 2 and res.index(next(r for r in res if r)) <= 14)

# --- fusão: briga (vídeo) + gritaria (áudio) na mesma câmera -> crítica
tmp = Path(tempfile.mkdtemp())
config.CFG["armazenamento"]["db"] = str(tmp / "t.db")
config.CFG["armazenamento"]["evidencias_dir"] = str(tmp / "ev")
db.init(tmp / "t.db")
from sv import alerts  # noqa: E402
a1 = alerts.raise_alert("cam1", "Sala 12", "briga", {"x": 1})
a2 = alerts.raise_alert("cam1", "Sala 12", "gritaria", {"dbfs": -8})
row = db.q("SELECT * FROM alerts WHERE id=?", (a1,), one=True)
ok &= check("fusão vídeo+áudio eleva para crítica", a1 == a2 and row["severity"] == "critica"
            and row["sources"] == "video+audio")
a3 = alerts.raise_alert("cam1", "Sala 12", "briga", {"x": 2})
ok &= check("cooldown evita alerta repetido", a3 is None)

print("\nTUDO OK" if ok else "\nHÁ FALHAS")
sys.exit(0 if ok else 1)
