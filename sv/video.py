"""Câmeras: um thread de captura por câmera + UM motor de inferência compartilhado (pose sempre; objetos sob demanda)."""
import logging
import os
import threading
import time
from collections import defaultdict, deque

import cv2
import numpy as np

from . import access, alerts, catalog, settings
from .heuristics import COCO_DANGER, COCO_PHONE, Heuristics, in_schedule
from . import detect, sources
from .clips import ClipBuffer
from .tracker import Tracker

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|timeout;5000000")
log = logging.getLogger("video")

WORKERS: dict = {}
ENGINE = {"status": {"device": "-", "ms_por_quadro": 0, "quadros_s": 0, "erro": "", "objetos": False}}
OBJ_ANALYTICS = {a["id"] for a in catalog.ANALYTICS if a["modelo"] == "objetos"}


def pick_device():
    dev = settings.get("motor").get("device", "auto")
    if dev != "auto":
        return dev
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            return "mps"
    except Exception:  # noqa: BLE001
        pass
    return "cpu"


def mask(src):
    s = str(src)
    if "@" in s and "://" in s:
        proto, rest = s.split("://", 1)
        return proto + "://***@" + rest.split("@", 1)[1]
    return s


class CameraWorker(threading.Thread):
    def __init__(self, cam, stop_all: threading.Event):
        super().__init__(daemon=True, name=f"cam-{cam['id']}")
        self.cam, self.stop_all, self.stop = cam, stop_all, threading.Event()
        self.id, self.name = cam["id"], cam["nome"]
        self.fps = float(cam.get("fps") or 4)
        src = str(cam["source"])
        self.kind = sources.parse(src)["kind"]
        self.is_file = self.kind == "file"
        self.is_webcam = self.kind == "webcam"
        self.src = src
        self.status = {"video": "iniciando", "audio": "iniciando" if cam.get("audio") else "desligado por política",
                       "last_frame": 0.0, "pessoas": 0, "erro": "", "resolucao": ""}
        self.alcance = cam.get("alcance") or "normal"
        self.prof = detect.profile(self.alcance)
        self.analysis_w = int(self.prof["largura"])
        self._lock = threading.Lock()
        self._latest = None
        self._last_taken = 0.0
        n = int(self.fps * 6)
        self.buffer = deque(maxlen=n)
        self.hist = defaultdict(lambda: deque(maxlen=max(n, int(self.fps * 8))))
        self.on = {a["id"] for a in catalog.ANALYTICS if catalog.enabled(cam, a["id"])}
        self.needs_objects = bool(self.on & OBJ_ANALYTICS)
        self.person_detector = cam.get("detector_pessoas") or "yolo"
        self.maos = None       # forma das mãos no último quadro (MediaPipe), quando o analítico de vape está ligado
        self.heur = Heuristics(cam.get("geometry"), self.fps)
        self.tracker = Tracker()
        self.audio = None
        self.clipbuf = ClipBuffer()
        self.jpeg = None
        self._last_preview = 0.0

    def stopped(self):
        return self.stop.is_set() or self.stop_all.is_set()

    def _open(self):
        from . import config
        cap = sources.open_video(self.src, config.path)
        if not cap.isOpened():
            cap.release()
            return None
        return cap

    def _on_frame(self, frame, now):
        """Recebe cada quadro da câmera: status, quadro para análise, buffer do vídeo, congelamento e prévia."""
        h0, w0 = frame.shape[:2]
        self.status.update(video="online", last_frame=now, resolucao=f"{w0}x{h0}")
        if w0 > self.analysis_w:
            frame = cv2.resize(frame, (self.analysis_w, int(h0 * self.analysis_w / w0)))
        with self._lock:
            self._latest = (now, frame)
        self.clipbuf.push(now, frame)
        if now - self._last_check >= 1.0:
            self._last_check = now
            g = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY)
            if self._prev_g is not None and float(np.mean(cv2.absdiff(g, self._prev_g))) < 0.4 and float(g.std()) < 60:
                self._still_since = self._still_since or now
                if now - self._still_since > self._frozen_s and not self.is_file:
                    alerts.raise_alert(self.id, self.name, "camera_congelada", {}, cooldown=1800)
            else:
                self._still_since = None
            self._prev_g = g
            # prévia ao vivo não depende da análise: se a análise atrasar, mostra o quadro cru
            if now - self._last_preview >= 2.0:
                try:
                    self._preview(frame, [], None)
                except Exception:  # noqa: BLE001
                    pass

    def _reader(self, cap, box):
        """Lê a câmera numa thread própria. Se o driver travar no read(), o laço principal percebe e reabre."""
        while not self.stopped() and not box["dead"]:
            try:
                ok, fr = cap.read()
            except Exception:  # noqa: BLE001
                ok, fr = False, None
            if not ok or fr is None:
                box["fail"] = True
                break
            with box["lock"]:
                box["frame"], box["t"], box["n"] = fr, time.time(), box["n"] + 1
        try:
            cap.release()
        except Exception:  # noqa: BLE001
            pass

    def run(self):
        m = settings.get("motor")
        offline_s = float(m.get("offline_s", 15))
        self._frozen_s = float(m.get("congelada_s", 30))
        self._prev_g, self._still_since, self._last_check = None, None, 0.0
        self.status.setdefault("reconexoes", 0)
        if self.is_file:
            self._run_file(offline_s)
        else:
            self._run_live(offline_s)
        self.status["video"] = "parada"

    def _run_live(self, offline_s):
        stall_s = 4.0 if self.is_webcam else 10.0        # sem quadro novo por esse tempo = travou
        last_ok, box = time.time(), None
        while not self.stopped():
            if box is None:
                cap = self._open()
                if cap is None:
                    self.status["video"] = "offline"
                    if time.time() - last_ok > offline_s:
                        alerts.raise_alert(self.id, self.name, "camera_offline", {"fonte": mask(self.src)}, cooldown=600)
                    self.stop.wait(2 if self.is_webcam else 3)
                    continue
                box = {"frame": None, "t": time.time(), "n": 0, "fail": False, "dead": False, "lock": threading.Lock()}
                threading.Thread(target=self._reader, args=(cap, box), daemon=True, name=f"leitor-{self.id}").start()
                seen_n = 0
                log.info("[%s] conectado", self.name)
            with box["lock"]:
                n, fr, t = box["n"], box["frame"], box["t"]
            if n != seen_n and fr is not None:
                seen_n = n
                last_ok = t
                self._on_frame(fr, t)
                continue
            if box["fail"] or time.time() - box["t"] > stall_s:
                motivo = "parou de enviar imagem" if box["fail"] else f"travou (sem imagem há {stall_s:.0f} s)"
                log.warning("[%s] câmera %s; reabrindo", self.name, motivo)
                box["dead"] = True                       # a thread antiga solta a câmera quando o driver liberar
                box = None
                self.status["video"] = "reconectando"
                self.status["reconexoes"] = self.status.get("reconexoes", 0) + 1
                self.stop.wait(1.0)
                continue
            self.stop.wait(0.005)

    def _run_file(self, offline_s):
        cap, last_ok, step = None, time.time(), 1
        while not self.stopped():
            if cap is None:
                cap = self._open()
                if cap is None:
                    self.status["video"] = "offline"
                    if time.time() - last_ok > offline_s:
                        alerts.raise_alert(self.id, self.name, "camera_offline", {"fonte": mask(self.src)}, cooldown=600)
                    self.stop.wait(3)
                    continue
                step = max(1, round((cap.get(cv2.CAP_PROP_FPS) or 25) / self.fps))
                log.info("[%s] conectado", self.name)
            for _ in range(step - 1):
                cap.grab()
            ok, frame = cap.read()
            if not ok:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue
            last_ok = time.time()
            self._on_frame(frame, last_ok)
            time.sleep(1.0 / self.fps)
        if cap is not None:
            cap.release()

    def wants_objects(self, smoke=False):
        """Precisa do detector de objetos? (celular/objeto perigoso; fumo só com modelo treinado de vape/cigarro)."""
        return self.needs_objects or (smoke and "fumo" in self.on)

    def take(self, now):
        if now - self._last_taken < 1.0 / self.fps:
            return None
        with self._lock:
            if self._latest is None or self._latest[0] <= self._last_taken:
                return None
            t, fr = self._latest
        self._last_taken = t
        return t, fr

    # ---------------- análise ----------------
    def _fire(self, aid, detail, frames):
        if not in_schedule(catalog.params_for(self.cam, aid).get("horarios", "")):
            return
        audio = self.audio.clip() if self.audio else None
        alerts.raise_alert(self.id, self.name, aid, detail, frames, audio=audio, cooldown=catalog.cooldown_for(self.cam, aid),
                           vlm_mode=catalog.vlm_mode(self.cam, aid), worker=self)

    def analyze(self, frame, dets, objs, now):
        ids = self.tracker.update([tuple(float(v) for v in b) for b, _ in dets], now)
        seen = set()
        for (b, kp), tid in zip(dets, ids):
            x1, y1, x2, y2 = (float(v) for v in b)
            self.hist[tid].append({"t": now, "box": (x1, y1, x2, y2), "c": ((x1 + x2) / 2, (y1 + y2) / 2),
                                   "feet": ((x1 + x2) / 2, y2), "h": y2 - y1, "kp": kp})
            seen.add(tid)
        for tid in [t for t, r in self.hist.items() if not r or r[-1]["t"] < now - 3]:
            del self.hist[tid]
        self.status["pessoas"] = len(seen)
        hs = [self.hist[t][-1]["h"] for t in seen]
        self.status["menor_pessoa_px"] = int(min(hs)) if hs else None

        H, W = frame.shape[:2]
        bw = 640 if self.alcance == "normal" else 1280      # longe: guarda quadros maiores para a IA enxergar
        self.buffer.append(cv2.resize(frame, (bw, int(H * bw / W))) if W > bw else frame)
        fr = list(self.buffer)
        P = lambda a: catalog.params_for(self.cam, a)  # noqa: E731
        on, h = self.on, self.heur

        if "queda" in on:
            for d in h.falls(self.hist, now, P("queda")):
                self._fire("queda", d, fr)
        if "briga" in on:
            for d in h.fights(self.hist, now, P("briga")):
                self._fire("briga", d, fr)
        if "perseguicao" in on:
            for d in h.chases(self.hist, now, P("perseguicao")):
                self._fire("perseguicao", d, fr)
        if "cerco" in on:
            for d in h.surrounds(self.hist, now, P("cerco")):
                self._fire("cerco", d, fr)
        if "isolamento" in on:
            for d in h.isolation(self.hist, now, P("isolamento")):
                self._fire("isolamento", d, fr)
        if "aglomeracao" in on:
            d = h.crowd(self.hist, now, P("aglomeracao"), W, H)
            if d:
                self._fire("aglomeracao", d, fr)
        if "zona_restrita" in on:
            for d in h.restricted(self.hist, now, W, H):
                self._fire("zona_restrita", d, fr)
        if "saida_desacompanhada" in on:
            for d in h.exit_alone(self.hist, now, P("saida_desacompanhada"), W, H):
                self._fire("saida_desacompanhada", d, fr)
        if "area_reservada" in on:
            for d in h.reserved(self.hist, now, W, H):
                self._fire("area_reservada", d, fr)
        if "fora_horario" in on:
            d = h.after_hours(self.hist, now, P("fora_horario"))
            if d:
                self._fire("fora_horario", d, fr)
        if "fumo" in on:
            for d in h.smoking(self.hist, now, P("fumo"), objs, self.maos):
                self._fire("fumo", d, fr)
        if "celular" in on and objs is not None:
            d = h.phones(self.hist, now, objs, P("celular"))
            if d:
                self._fire("celular", d, fr)
        if "objeto_perigoso" in on and objs is not None:
            d = h.dangerous(objs, P("objeto_perigoso"), self.hist, now)
            if d:
                self._fire("objeto_perigoso", d, fr)
        if "linha" in on:
            for d in h.crossings(self.hist, now, W, H):
                access.record_crossing(self.id, d["t"], d["sentido"])

        NOMES = {67: "celular", 43: "faca", 76: "tesoura", 34: "taco", 1001: "vape", 1002: "cigarro", 39: "garrafa", 41: "copo"}
        vistos = {}
        for c, b, s in objs or []:
            n = NOMES.get(c)
            if n and s > vistos.get(n, 0):
                vistos[n] = s
        self.status["objetos_vistos"] = ", ".join(f"{n} {int(s*100)}%" for n, s in sorted(vistos.items(), key=lambda x: -x[1])) if objs is not None else None
        self.status["esqueleto"] = sum(1 for tid in seen if self.hist[tid][-1].get("kp") is not None)
        self.status["diagnostico"] = {k: v for k, v in h.debug.items() if v and (k not in ("fumo", "vape_obj") or "fumo" in on) and (k != "objeto" or "objeto_perigoso" in on) and (k != "celular" or "celular" in on)}
        if "fumo" in on and self.maos is not None:
            self.status["diagnostico"]["maos"] = ", ".join(f"{e} ({n} dedos dobrados)" for _, _, e, n in self.maos) or "nenhuma mão vista de perto"
        if now - self._last_preview >= 1.0:
            self._last_preview = now
            self._preview(frame, seen, objs)

    def _preview(self, frame, seen, objs):
        img = frame.copy()
        H, W = img.shape[:2]
        for tid in seen:
            x1, y1, x2, y2 = map(int, self.hist[tid][-1]["box"])
            cv2.rectangle(img, (x1, y1), (x2, y2), (255, 163, 75), 2)
            cv2.putText(img, f"#{tid}", (x1, max(14, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        NOMES = {67: "celular", 43: "faca", 76: "tesoura", 34: "taco", 1001: "vape", 1002: "cigarro"}
        for c, b, s in objs or []:
            if s < 0.25 and c not in (43, 76, 34):
                continue
            x1, y1, x2, y2 = map(int, b)
            cv2.rectangle(img, (x1, y1), (x2, y2), (60, 60, 230), 2)
            cv2.putText(img, f"{NOMES.get(c, c)} {int(s*100)}%", (x1, max(14, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (60, 60, 230), 2)
        geo = self.cam.get("geometry") or {}
        if geo.get("linha"):
            ln = geo["linha"]
            cv2.line(img, (int(ln["p1"][0] * W), int(ln["p1"][1] * H)),
                     (int(ln["p2"][0] * W), int(ln["p2"][1] * H)), (200, 87, 121), 2)
        colors = {"restrita": (24, 35, 180), "saida": (13, 55, 147), "reservada": (130, 60, 120), "contagem": (211, 92, 23)}
        for z in geo.get("zonas", []) or []:
            pts = np.array([[int(x * W), int(y * H)] for x, y in z["poligono"]], np.int32)
            cv2.polylines(img, [pts], True, colors.get(z.get("tipo"), (240, 164, 182)), 2)
            cv2.putText(img, z.get("nome", ""), tuple(pts[0]), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        ok, buf = cv2.imencode(".jpg", cv2.resize(img, (640, int(H * 640 / W))), [cv2.IMWRITE_JPEG_QUALITY, 72])
        if ok:
            self.jpeg = buf.tobytes()


SMOKE_IDS = {1001, 1002}       # vape, cigarro
FOOD_IDS = {39, 40, 41, 42, 44, 46, 47, 48, 49, 52, 53, 54, 55, 79}   # garrafa, copo, talheres, comida, escova
DANGER_IDS = set(COCO_DANGER)


def build_object_detector(m, device):
    """RF-DETR (padrão) ou YOLO para objetos. Se o RF-DETR não estiver instalado, cai para o YOLO."""
    if m.get("detector_objetos", "rfdetr") == "rfdetr":
        try:
            from .rfdetr_backend import RFDETRDetector
            return RFDETRDetector(m.get("rfdetr_tamanho", "small"), m.get("rfdetr_pesos", ""),
                                  m.get("rfdetr_classes", ""), m.get("device", "auto")), ""
        except Exception as e:  # noqa: BLE001
            log.warning("RF-DETR indisponível (%s); usando YOLO para objetos", e)
            err = f"RF-DETR indisponível ({str(e)[:120]}); usando YOLO"
    else:
        err = ""
    return detect.YoloObjects(m.get("modelo_objetos", "yolo26n.pt"), device), err


class InferenceEngine(threading.Thread):
    """YOLO26 = pessoas + esqueleto (pose). RF-DETR = objetos (e pessoas nas câmeras marcadas)."""

    def __init__(self, stop: threading.Event):
        super().__init__(daemon=True, name="inferencia")
        self.stop = stop
        self.det = None
        self.det_key = None

    def _objdet(self, m, device, st):
        key = (m.get("detector_objetos", "rfdetr"), m.get("rfdetr_tamanho"), m.get("rfdetr_pesos"),
               m.get("rfdetr_classes"), m.get("modelo_objetos"), m.get("device"))
        if self.det is None or key != self.det_key:
            self.det, err = build_object_detector(m, device)
            self.det_key = key
            st["objetos"] = self.det.label
            st["objetos_erro"] = err
        return self.det

    def run(self):
        st = ENGINE["status"]
        m = settings.get("motor")
        try:
            from ultralytics import YOLO
            pose = YOLO(m.get("modelo_pose", "yolo26n-pose.pt"))
        except Exception as e:  # noqa: BLE001
            st["erro"] = f"modelo: {e}"
            log.error("não carregou o modelo de pose: %s", e)
            return
        device = pick_device()
        st["device"] = device
        bs = int(m.get("lote", 10))
        log.info("motor de inferência pronto (%s, lote %d)", device, bs)
        n_done, t_win = 0, time.time()
        while not self.stop.is_set():
            now = time.time()
            jobs = []
            for w in list(WORKERS.values()):
                got = w.take(now) if not w.stopped() else None
                if got:
                    jobs.append((w, got[0], got[1]))
            if not jobs:
                self.stop.wait(0.01)
                continue
            m = settings.get("motor")
            conf = m.get("conf", 0.4)
            # o detector entrega a partir de 15%; cada analítico aplica o próprio corte (faca na mão aceita menos)
            conf_obj = min(float(m.get("conf_objetos", 0.3)), 0.15)
            custom = {c.strip().lower() for c in str(m.get("rfdetr_classes", "")).split(",")}
            # vape/fumo está fora da plataforma (catalog.ARQUIVADOS): nada de vape roda enquanto não voltar
            smoke = any(a["id"] == "fumo" for a in catalog.ANALYTICS) and (
                m.get("detector_vape", "yoloe") != "desligado" or bool(m.get("maos_fechadas", True))
                or (m.get("detector_objetos", "rfdetr") == "rfdetr" and bool(custom & {"vape", "cigarro", "cigarette", "e-cigarette", "pod"})))
            hands = bool(m.get("objetos_nas_maos", True))
            groups = {}
            for j in jobs:                       # agrupa por alcance (mesma resolução vai no mesmo lote)
                groups.setdefault(j[0].alcance, []).append(j)
            for alc, gjobs in groups.items():
                prof = detect.profile(alc)
                step = bs if not prof["tiles"] else 1
                for i in range(0, len(gjobs), step):
                    chunk = gjobs[i:i + step]
                    t0 = time.time()
                    try:
                        results = self._infer(chunk, pose, prof, device, conf, conf_obj, smoke, hands, m, st)
                    except Exception as e:  # noqa: BLE001
                        st["erro"] = str(e)[:200]
                        log.warning("inferência falhou: %s", e)
                        self.stop.wait(0.5)
                        continue
                    st["ms_por_quadro"] = round((time.time() - t0) * 1000 / len(chunk), 1)
                    st["erro"] = ""
                    for (w, t, fr), (dets, objs) in zip(chunk, results):
                        try:
                            w.analyze(fr, dets, objs, t)
                        except Exception:  # noqa: BLE001
                            log.exception("[%s] erro na análise", w.name)
                    n_done += len(chunk)
            if time.time() - t_win >= 5:
                st["quadros_s"] = round(n_done / (time.time() - t_win), 1)
                n_done, t_win = 0, time.time()

    def _infer(self, chunk, pose, prof, device, conf, conf_obj, smoke, hands, m, st):
        """Retorna, por job, (dets_pessoas[(box, kp|None)], objetos[(id, box, score)] | None)."""
        n = len(chunk)
        dets = [None] * n
        objs = [None] * n
        # com o analítico de vape: também comida/bebida/escova, para não confundir "levar à boca" com tragada
        wanted_obj = {COCO_PHONE, *DANGER_IDS} | ((SMOKE_IDS | FOOD_IDS) if smoke else set())

        # 1) pessoas: YOLO26-pose (padrão) ou RF-DETR (câmeras de portão/contagem)
        pose_idx = [k for k, (w, _, _) in enumerate(chunk) if w.person_detector != "rfdetr"]
        rf_idx = [k for k, (w, _, _) in enumerate(chunk) if w.person_detector == "rfdetr"]
        pose_items = {}
        if pose_idx:
            res = detect.run(pose, [chunk[k][2] for k in pose_idx], prof, device, conf, [0], "pose")
            for k, items in zip(pose_idx, res):
                pose_items[k] = items
                dets[k] = [(b, kp) for b, s, kp in items]
        if rf_idx:
            det = self._objdet(m, device, st)
            res = detect.run_objects(det, [chunk[k][2] for k in rf_idx], prof, min(conf, conf_obj), {0} | wanted_obj)
            for k, items in zip(rf_idx, res):
                dets[k] = [(b, None) for b, s, c in items if c == 0 and s >= conf]
                if chunk[k][0].wants_objects(smoke):
                    objs[k] = [(c, b.tolist(), s) for b, s, c in items if c != 0]

        # 2) objetos: RF-DETR no quadro inteiro + recortes nas mãos
        need = [k for k in pose_idx if chunk[k][0].wants_objects(smoke)]
        if need:
            det = self._objdet(m, device, st)
            full = detect.run_objects(det, [chunk[k][2] for k in need], prof, conf_obj, wanted_obj)
            extra = [[] for _ in need]
            fr_regs = []
            for k in need:
                fr = chunk[k][2]
                fr_regs.append((fr, detect.hand_regions(pose_items.get(k, []), fr.shape[1], fr.shape[0])))
            if hands:
                extra = detect.run_hands(det, fr_regs, conf_obj, wanted_obj)
                st["recortes_maos"] = sum(len(r) for _, r in fr_regs)
            vape_kk = [i for i, k in enumerate(need) if "fumo" in chunk[k][0].on]
            if vape_kk:
                vx = self._vape(m, st, [fr_regs[i] for i in vape_kk])
                for i, items in zip(vape_kk, vx):
                    extra[i] = list(extra[i]) + items
                maos = self._maos(m, st, [fr_regs[i] for i in vape_kk])
                for i, hs in zip(vape_kk, maos):
                    chunk[need[i]][0].maos = hs
            for k, a, b in zip(need, full, extra):
                objs[k] = [(c, bx.tolist(), s) for bx, s, c in detect.nms_by_class(a + b)]
        return list(zip(dets, objs))

    # ---- vape: YOLOE por texto nos recortes das mãos ----
    def _vape(self, m, st, fr_regs):
        modo = m.get("detector_vape", "yoloe")
        if modo != "yoloe":
            return [[] for _ in fr_regs]
        key = (m.get("vape_palavras"), m.get("device"))
        if getattr(self, "vape_key", None) != key:
            self.vape_key = key
            try:
                from .vape import VapeDetector
                self.vape_det = VapeDetector(m.get("vape_palavras") or None, device=m.get("device", "auto"))
                st["vape"], st["vape_erro"] = self.vape_det.label, ""
            except Exception as e:  # noqa: BLE001
                self.vape_det = None
                st["vape"], st["vape_erro"] = "", f"detector de vape indisponível: {str(e)[:160]}"
                log.warning("detector de vape indisponível: %s", e)
        if not self.vape_det:
            return [[] for _ in fr_regs]
        crops, owner = [], []
        for fi, (fr, regs) in enumerate(fr_regs):
            for (x0, y0, x1, y1) in regs:
                crops.append(fr[y0:y1, x0:x1])
                owner.append((fi, x0, y0))
        out = [[] for _ in fr_regs]
        if crops:
            res = self.vape_det.items(crops, float(m.get("vape_conf", 0.25)))
            for (fi, x0, y0), items in zip(owner, res):
                out[fi] += [(b + np.array([x0, y0, x0, y0]), sc, c) for b, sc, c in items]
        return out

    # ---- forma da mão (fechada/aberta) com MediaPipe ----
    def _maos(self, m, st, fr_regs):
        if not m.get("maos_fechadas", True):
            return [None for _ in fr_regs]
        if not hasattr(self, "hand_det"):
            try:
                from .vape import HandShape
                self.hand_det = HandShape()
                st["maos"], st["maos_erro"] = self.hand_det.label, ""
            except Exception as e:  # noqa: BLE001
                self.hand_det = None
                st["maos"], st["maos_erro"] = "", f"forma da mão indisponível: {str(e)[:160]}"
                log.warning("forma da mão indisponível: %s", e)
        if not self.hand_det:
            return [None for _ in fr_regs]
        out = []
        for fr, regs in fr_regs:
            hs = []
            for (x0, y0, x1, y1) in regs:
                try:
                    hs += self.hand_det.maos(fr[y0:y1, x0:x1], x0, y0)
                except Exception as e:  # noqa: BLE001
                    log.debug("mão: %s", e)
            out.append(hs)
        return out


def camera_online(cam_id):
    w = WORKERS.get(cam_id)
    return bool(w and w.status["video"] == "online" and time.time() - w.status["last_frame"] < 5)
