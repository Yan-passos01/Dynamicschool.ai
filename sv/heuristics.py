"""Etapa 1: heurísticas sobre pose + tracking (e detector de objetos quando o analítico pede).

Cada track guarda registros {"t","box","c","feet","h","kp"} em pixels do quadro analisado.
Cada método recebe os parâmetros do analítico já mesclados (padrão do catálogo + câmera).
"""
import math
from collections import defaultdict, deque
from datetime import datetime

import numpy as np

NOSE, L_SH, R_SH, L_WR, R_WR, L_HIP, R_HIP = 0, 5, 6, 9, 10, 11, 12
COCO_PHONE = 67
COCO_DANGER = {43: "faca", 76: "tesoura", 34: "taco"}
SMOKE_OBJ = {1001: "vape", 1002: "cigarro"}   # YOLOE por texto ou RF-DETR treinado
FOOD = {39, 40, 41, 42, 44, 46, 47, 48, 49, 52, 53, 54, 55, 79}   # garrafa, copo, talheres, comida, escova de dentes


def in_schedule(spec):
    """'07:00-12:30, 13:00-18:00' -> True se agora estiver dentro. Vazio = sempre."""
    if not spec:
        return True
    items = spec if isinstance(spec, list) else [s for s in str(spec).replace(";", ",").split(",")]
    now = datetime.now().strftime("%H:%M")
    ok_any = False
    for w in items:
        w = w.strip()
        if "-" not in w:
            continue
        ok_any = True
        a, b = [x.strip() for x in w.split("-", 1)]
        if (a <= now <= b) if a <= b else (now >= a or now <= b):
            return True
    return not ok_any


def torso_angle(kp):
    if kp is None:
        return None
    pts = kp[[L_SH, R_SH, L_HIP, R_HIP]]
    if (pts[:, 2] < 0.3).any():
        return None
    sh, hp = pts[:2, :2].mean(axis=0), pts[2:, :2].mean(axis=0)
    dx, dy = sh[0] - hp[0], sh[1] - hp[1]
    if abs(dx) + abs(dy) < 1e-3:
        return None
    return math.degrees(math.atan2(abs(dx), abs(dy)))


def is_lying(rec, ang_thr):
    a = torso_angle(rec["kp"])
    if a is not None:
        return a > ang_thr
    x1, y1, x2, y2 = rec["box"]
    return (x2 - x1) > 1.3 * (y2 - y1)


def _pt(rec, i, thr=0.3):
    kp = rec["kp"]
    if kp is None or kp[i, 2] < thr:
        return None
    return float(kp[i, 0]), float(kp[i, 1])


L_EL, R_EL, L_EYE, R_EYE = 7, 8, 1, 2


def _scale(r):
    """Escala do corpo: largura dos ombros (funciona de perto, quando a caixa da pessoa é cortada pela imagem)."""
    a, b = _pt(r, L_SH, 0.25), _pt(r, R_SH, 0.25)
    if a and b and math.dist(a, b) > 8:
        return math.dist(a, b)
    return max(r["h"], 1) * 0.28


def _speed(recs, key, h):
    best = 0.0
    for a, b in zip(recs, recs[1:]):
        dt = b["t"] - a["t"]
        if dt <= 0:
            continue
        pa, pb = key(a), key(b)
        if pa is None or pb is None:
            continue
        best = max(best, math.dist(pa, pb) / dt / max(h, 1))
    return best


def limb_speed(recs, h):
    return max(_speed(recs, lambda r: _pt(r, L_WR), h), _speed(recs, lambda r: _pt(r, R_WR), h),
               _speed(recs, lambda r: r["c"], h))


def velocity(recs):
    """Vetor velocidade médio do centro (px/s) no histórico dado."""
    if len(recs) < 2 or recs[-1]["t"] - recs[0]["t"] <= 0:
        return np.zeros(2)
    return (np.array(recs[-1]["c"]) - np.array(recs[0]["c"])) / (recs[-1]["t"] - recs[0]["t"])


def point_in_poly(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1:
            inside = not inside
    return inside


def _active(hist, now):
    return {tid: recs for tid, recs in hist.items() if recs and recs[-1]["t"] >= now - 0.4}


class Heuristics:
    def __init__(self, geometry, fps):
        self.geo = geometry or {}
        self.fps = fps
        self.pair_hits = defaultdict(deque)
        self.chase = {}
        self.since = {}              # chave -> início da condição
        self.side = {}
        self.fired_fall = {}
        self.mouth = defaultdict(deque)
        self.mouth_state = {}
        self.obj_hist = deque(maxlen=8)
        self.mouth_since = {}
        self.objeto_na_mao = {}
        self.mao_aberta = {}
        self.debug = {}

    def _hold(self, key, cond, now, dur, rearm=None, gap=0.0):
        """True uma vez quando `cond` se mantém por `dur` segundos.
        gap: tolera falhas curtas (o detector perder o objeto por 1 ou 2 quadros não zera a contagem)."""
        if not hasattr(self, "last_true"):
            self.last_true = {}
        if not cond:
            lt = self.last_true.get(key)
            if lt is None or now - lt > gap:
                self.since.pop(key, None)
            return False
        self.last_true[key] = now
        start = self.since.setdefault(key, now)
        if now - start >= dur:
            self.since[key] = now + (rearm if rearm is not None else dur)
            return True
        return False

    def held_for(self, key, now):
        st = self.since.get(key)
        return max(0.0, now - st) if st is not None and st <= now else 0.0

    def _zones(self, tipo):
        return [z for z in self.geo.get("zonas", []) or [] if z.get("tipo") == tipo]

    def _in_zone(self, rec, z, W, H):
        return point_in_poly((rec["feet"][0] / W, rec["feet"][1] / H), z["poligono"])

    # ---------- queda ----------
    def falls(self, hist, now, p):
        ang, dur, before = p["angulo_deitado"], p["duracao_s"], p["em_pe_antes_s"]
        out = []
        for tid, recs in hist.items():
            recent = [r for r in recs if r["t"] >= now - dur]
            if len(recent) < max(3, int(self.fps * dur * 0.6)) or not all(is_lying(r, ang) for r in recent):
                continue
            was_up = any(not is_lying(r, ang) for r in recs if now - dur - before <= r["t"] < now - dur)
            if was_up and now - self.fired_fall.get(tid, -1e9) > 30:
                self.fired_fall[tid] = now
                out.append({"track": int(tid)})
        return out

    # ---------- briga ----------
    def fights(self, hist, now, p):
        act = _active(hist, now)
        ids = sorted(act)
        out = []
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                ra, rb = act[a][-1], act[b][-1]
                hm = (ra["h"] + rb["h"]) / 2
                if math.dist(ra["c"], rb["c"]) / max(hm, 1) > p["dist_rel"]:
                    continue
                sa = limb_speed([r for r in act[a] if r["t"] >= now - 1.0], ra["h"])
                sb = limb_speed([r for r in act[b] if r["t"] >= now - 1.0], rb["h"])
                if max(sa, sb) < p["vel_rel"]:
                    continue
                q = self.pair_hits[(a, b)]
                q.append(now)
                while q and q[0] < now - 2.0:
                    q.popleft()
                if len(q) >= max(2, int(self.fps * p["duracao_s"])):
                    q.clear()
                    out.append({"tracks": [int(a), int(b)], "vel_rel": round(max(sa, sb), 2)})
        return out

    # ---------- perseguição ----------
    def chases(self, hist, now, p):
        act = _active(hist, now)
        vel = {}
        for tid, recs in act.items():
            r1 = [r for r in recs if r["t"] >= now - 1.0]
            v = velocity(r1)
            sp = float(np.linalg.norm(v)) / max(recs[-1]["h"], 1)
            if sp >= p["vel_rel"]:
                vel[tid] = (v, sp)
        out = []
        ids = sorted(vel)
        live = set()
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                va, vb = vel[a][0], vel[b][0]
                cos = float(va @ vb / (np.linalg.norm(va) * np.linalg.norm(vb) + 1e-9))
                ra, rb = act[a][-1], act[b][-1]
                d = math.dist(ra["c"], rb["c"]) / max((ra["h"] + rb["h"]) / 2, 1)
                key = (a, b)
                if cos > 0.7 and d <= p["dist_rel"]:
                    live.add(key)
                    if self._hold(("chase",) + key, True, now, p["duracao_s"], rearm=60):
                        out.append({"tracks": [int(a), int(b)], "vel_rel": round(max(vel[a][1], vel[b][1]), 2)})
        for k in [k for k in self.since if k[0] == "chase" and k[1:] not in live]:
            self.since.pop(k, None)
        return out

    # ---------- cerco ----------
    def surrounds(self, hist, now, p):
        last = {tid: r[-1] for tid, r in _active(hist, now).items()}
        out = []
        for tid, r in last.items():
            n = sum(1 for o, ro in last.items() if o != tid and math.dist(r["c"], ro["c"]) / max(r["h"], 1) <= p["raio_rel"])
            if self._hold(("cerco", tid), n >= p["min_vizinhos"], now, p["duracao_s"], rearm=60):
                out.append({"track": int(tid), "vizinhos": n})
        return out

    # ---------- isolamento ----------
    def isolation(self, hist, now, p):
        last = {tid: r for tid, r in _active(hist, now).items()}
        out = []
        for tid, recs in last.items():
            r = recs[-1]
            alone = all(math.dist(r["c"], o[-1]["c"]) / max(r["h"], 1) > p["raio_rel"]
                        for o_id, o in last.items() if o_id != tid)
            still = float(np.linalg.norm(velocity(recs))) / max(r["h"], 1) < 0.2
            if self._hold(("iso", tid), alone and still, now, p["duracao_s"], rearm=900):
                out.append({"track": int(tid), "minutos": round(p["duracao_s"] / 60, 1)})
        return out

    # ---------- aglomeração ----------
    def crowd(self, hist, now, p, W, H):
        zs = self._zones("contagem")
        n = 0
        for recs in _active(hist, now).values():
            if zs and not any(self._in_zone(recs[-1], z, W, H) for z in zs):
                continue
            n += 1
        if self._hold(("crowd",), n > p["limite"], now, p["duracao_s"], rearm=300):
            return {"pessoas": n, "limite": p["limite"]}
        return None

    # ---------- zonas ----------
    def restricted(self, hist, now, W, H):
        out = []
        act = _active(hist, now)
        for z in self._zones("restrita"):
            if not in_schedule(z.get("horarios", "")):
                self.since.pop(("zr", z["nome"]), None)
                continue
            inside = [t for t, r in act.items() if self._in_zone(r[-1], z, W, H)]
            if self._hold(("zr", z["nome"]), bool(inside), now, float(z.get("duracao_s", 5)), rearm=120):
                out.append({"zona": z["nome"], "pessoas": len(inside)})
        return out

    def exit_alone(self, hist, now, p, W, H):
        out = []
        act = _active(hist, now)
        for z in self._zones("saida"):
            if not in_schedule(z.get("horarios", "")):
                continue
            inside = [t for t, r in act.items() if self._in_zone(r[-1], z, W, H)]
            alone = False
            if len(inside) == 1:
                r = act[inside[0]][-1]
                alone = all(math.dist(r["c"], o[-1]["c"]) / max(r["h"], 1) > p["raio_rel"]
                            for t, o in act.items() if t != inside[0])
            if self._hold(("sa", z["nome"]), alone, now, float(z.get("duracao_s", 5)), rearm=60):
                out.append({"zona": z["nome"]})
        return out

    def reserved(self, hist, now, W, H):
        out = []
        act = _active(hist, now)
        for z in self._zones("reservada"):
            if not in_schedule(z.get("horarios", "")):
                continue
            n = sum(1 for r in act.values() if self._in_zone(r[-1], z, W, H))
            if self._hold(("ar", z["nome"]), n == 2, now, float(z.get("duracao_s", 180)), rearm=600):
                out.append({"zona": z["nome"], "pessoas": 2, "minutos": round(float(z.get("duracao_s", 180)) / 60, 1)})
        return out

    def after_hours(self, hist, now, p):
        n = len(_active(hist, now))
        if self._hold(("fh",), n > 0 and in_schedule(p["horarios_fechado"]), now, p["duracao_s"], rearm=300):
            return {"pessoas": n}
        return None

    # ---------- fumo / vape: mão à boca repetida ----------
    def smoking(self, hist, now, p, objs=None, maos=None):
        """Vape/cigarro. Dispara por (a) objeto vape/cigarro na mão ou na boca por vape_segundos, ou
        (b) mão FECHADA (segurando algo) parada na boca por tempo_na_boca_s, 'vezes' vezes na janela.
        Não conta: mão aberta no rosto, mão segurando faca/celular/garrafa/copo/comida/escova."""
        out = []
        smoke = [(SMOKE_OBJ[c], b, s) for c, b, s in (objs or []) if c in SMOKE_OBJ]
        for tid, recs in _active(hist, now).items():
            r = recs[-1]
            nose = _pt(r, NOSE)
            wrists = [w for w in (_pt(r, L_WR), _pt(r, R_WR)) if w]
            # (a) objeto vape/cigarro na mão ou na boca: sinal forte
            if smoke:
                sc0 = _scale(r)
                hit = None
                for name, b, sv in smoke:
                    c = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
                    perto = [q for q in wrists + ([nose] if nose else []) if math.dist(q, c) / sc0 < 1.0]
                    inside = r["box"][0] <= c[0] <= r["box"][2] and r["box"][1] <= c[1] <= r["box"][3]
                    if perto or (not wrists and inside):
                        hit = (name, sv)
                        break
                self.debug["vape_obj"] = f"{hit[0]} {int(hit[1]*100)}% na mão/boca" if hit else ""
                if self._hold(("fumo_obj", tid), hit is not None, now, float(p.get("vape_segundos", 1.0)), rearm=5):
                    out.append({"track": int(tid), "objeto": hit[0], "confianca": round(hit[1], 2), "fonte": "objeto na mão/boca"})
                    continue
            # (b) mão levada repetidamente à boca (só esqueleto). Tolerante a mão tapando o rosto:
            #     pulso com confiança baixa conta, e sem pulso visível usa o cotovelo levantado.
            sc = _scale(r)
            face = nose or _pt(r, L_EYE, 0.25) or _pt(r, R_EYE, 0.25)
            near = False
            # objeto conhecido na mão (faca, tesoura, taco, celular): não é gesto de fumar
            held = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, b) for c, b, s in (objs or [])
                    if (c in COCO_DANGER or c == COCO_PHONE or c in FOOD) and s >= 0.18]
            exigir = int(p.get("exigir_mao_fechada", 1)) == 1

            def aberta(w):
                """True se o MediaPipe viu essa mão e ela está aberta (sem forma conhecida = não bloqueia)."""
                if not exigir or not maos:
                    return False
                perto = [(math.dist(w, (hx, hy)), est) for hx, hy, est, _ in maos if math.dist(w, (hx, hy)) / sc < 0.9]
                return bool(perto) and min(perto)[1] == "aberta"
            def segura(w):
                return any(math.dist(w, (cx, cy)) / sc < 1.2 or (b[0] <= w[0] <= b[2] and b[1] <= w[1] <= b[3]) for cx, cy, b in held)
            if face:
                for pw in [w for w in (_pt(r, L_WR, 0.15), _pt(r, R_WR, 0.15)) if w]:
                    if math.dist(pw, face) / sc < p.get("distancia_rel", 0.95):
                        if segura(pw):
                            self.objeto_na_mao[tid] = now
                        elif aberta(pw):
                            self.mao_aberta[tid] = now
                        else:
                            near = True
                if near and now - self.objeto_na_mao.get(tid, 0) < 3:
                    near = False          # acabou de segurar um objeto: não conta como fumo
                if not near:
                    for el, sh in ((L_EL, L_SH), (R_EL, R_SH)):
                        e, o = _pt(r, el, 0.3), _pt(r, sh, 0.3)
                        wr = _pt(r, L_WR if el == L_EL else R_WR, 0.15)
                        if e and o and not wr and e[1] < o[1] + 0.15 * sc and abs(e[0] - face[0]) < 1.6 * sc:
                            near = True
            # permanência: a mão precisa FICAR na boca (tempo_na_boca_s) para contar uma tragada;
            # precisa afastar por 0,4 s antes da próxima
            st = self.mouth_since.get(tid)
            if st is None or st[0] != near:
                self.mouth_since[tid] = (near, now)
                st = (near, now)
            stable = now - st[1] >= (float(p.get("tempo_na_boca_s", 1.0)) if near else 0.4)
            prev = self.mouth_state.get(tid, False)
            if stable and near != prev:
                self.mouth_state[tid] = near
                if near:
                    self.mouth[tid].append(now)
            q = self.mouth[tid]
            win = float(p.get("janela_s", 60))
            while q and q[0] < now - win:
                q.popleft()
            need = int(p.get("vezes", 3))
            agora = f", mão na boca há {now - st[1]:.1f} s" if near else (", mão aberta no rosto (não conta)" if now - self.mao_aberta.get(tid, 0) < 1 else "")
            self.debug["fumo"] = f"{len(q)}/{need} vezes em {int(win)} s{agora}"
            if len(q) >= need:
                q.clear()
                out.append({"track": int(tid), "repeticoes": need, "fonte": "gesto mão-boca"})
        return out

    # ---------- objetos (detector) ----------
    def phones(self, hist, now, objs, p):
        """Pessoa com celular: celular perto do pulso (esqueleto) ou, sem esqueleto, dentro da caixa da pessoa."""
        act = _active(hist, now)
        centers = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for c, b, s in objs if c == COCO_PHONE and s >= 0.25]
        n = 0
        for recs in act.values():
            r = recs[-1]
            x1, y1, x2, y2 = r["box"]
            wrists = [w for w in (_pt(r, L_WR), _pt(r, R_WR)) if w]
            for c in centers:
                if wrists:
                    ok = any(math.dist(w, c) / max(r["h"], 1) < 0.30 for w in wrists)
                else:
                    ok = x1 <= c[0] <= x2 and y1 <= c[1] <= y2
                if ok:
                    n += 1
                    break
        dur = float(p.get("duracao_s", 3))
        # o intervalo entre alertas é controlado pelo "Intervalo mínimo entre alertas" do analítico
        fired = self._hold(("cel",), n >= p["min_pessoas"], now, dur, rearm=0, gap=1.5)
        t = self.held_for(("cel",), now)
        self.debug["celular"] = f"{n} pessoa(s) com celular, {min(t, dur):.1f}/{dur:g} s" if n or t else ""
        if fired:
            return {"pessoas_com_celular": n, "segundos": dur}
        return None

    def dangerous(self, objs, p, hist=None, now=None):
        """Faca/tesoura/taco. Aceita confiança mais baixa quando o objeto está na mão de alguém.
        Dispara com N detecções nos últimos 8 quadros (não precisa ser seguido)."""
        conf = float(p.get("conf_min", 0.30))
        conf_mao = float(p.get("conf_na_mao", 0.18))
        wrists = []
        if hist is not None:
            for recs in _active(hist, now).values():
                r = recs[-1]
                wrists += [(w, _scale(r)) for w in (_pt(r, L_WR, 0.15), _pt(r, R_WR, 0.15)) if w]
        hits = []
        for c, b, s in objs:
            if c not in COCO_DANGER:
                continue
            ctr = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            na_mao = any(math.dist(w, ctr) / sc < 1.4 or (b[0] <= w[0] <= b[2] and b[1] <= w[1] <= b[3]) for w, sc in wrists)
            if s >= conf or (na_mao and s >= conf_mao):
                hits.append((COCO_DANGER[c], round(s, 2), na_mao))
        self.obj_hist.append(hits)
        need = max(1, int(p.get("quadros_min", 2)))
        n = sum(1 for h in self.obj_hist if h)
        best = max((h for hs in self.obj_hist for h in hs), key=lambda h: h[1], default=None)
        self.debug["objeto"] = f"{best[0]} {int(best[1]*100)}%{' na mão' if best[2] else ''}, {n}/{need} quadros" if best else ""
        if n >= need:
            found = sorted({h[0] for hs in self.obj_hist for h in hs})
            top = max(h[1] for hs in self.obj_hist for h in hs)
            mao = any(h[2] for hs in self.obj_hist for h in hs)
            self.obj_hist.clear()
            return {"objetos": found, "confianca": top, "na_mao": mao}
        return None

    # ---------- linha virtual ----------
    def crossings(self, hist, now, W, H):
        line = self.geo.get("linha")
        if not line:
            return []
        p1 = np.array([line["p1"][0] * W, line["p1"][1] * H])
        p2 = np.array([line["p2"][0] * W, line["p2"][1] * H])
        d = p2 - p1
        entrada = line.get("entrada", "direita")
        out = []
        for tid, recs in _active(hist, now).items():
            r = recs[-1]
            f = np.array(r["feet"]) if abs(d[0]) >= abs(d[1]) else np.array(r["c"])
            s = float(np.sign(d[0] * (f[1] - p1[1]) - d[1] * (f[0] - p1[0])))
            prev = self.side.get(tid)
            if s != 0:
                self.side[tid] = (s, f)
            if prev is None or s == 0 or prev[0] == s:
                continue
            mv = f - prev[1]
            dirs = {"direita": mv[0] > 0, "esquerda": mv[0] < 0, "descendo": mv[1] > 0, "subindo": mv[1] < 0}
            out.append({"track": int(tid), "sentido": "entrada" if dirs.get(entrada, False) else "saida", "t": now})
        for tid in list(self.side):
            if tid not in hist:
                self.side.pop(tid, None)
        return out
