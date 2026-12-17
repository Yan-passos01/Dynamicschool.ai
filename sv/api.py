"""API REST + painel. Tudo exige login, exceto o Monitor do Control iD e o webhook do WhatsApp."""
import base64
import hashlib
import hmac
import json
import re
import shutil
import subprocess
import time
import unicodedata

from fastapi import File, UploadFile, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import access, catalog, config, controlid, db, settings, supervisor, telegram, vlm, whatsapp
from .alerts import evid_dir
from . import sources
from . import audio as audio_mod
from .audio import ASR_STATUS
from .video import ENGINE, WORKERS, mask

app = FastAPI(title="dynamicschool.ai", docs_url=None, redoc_url=None, openapi_url=None)
STATIC = config.BASE / "sv" / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
PUBLIC = ("/login", "/api/login", "/static/", "/api/aba/", "/api/notifications/", "/api/whatsapp/webhook")
COOKIE = "epic_sessao"
IA_COOKIE = "epic_ia"
IA_PROTECTED = ("/api/settings/ia", "/api/settings/asr", "/api/ia/senha")


def _token():
    a = settings.auth()
    msg = f"admin|{a.get('hash', '')}".encode()
    return hmac.new(a["secret"].encode(), msg, hashlib.sha256).hexdigest()


@app.middleware("http")
async def auth_mw(request: Request, call_next):
    p = request.url.path
    if not p.startswith(PUBLIC) and not (p == "/api/logo" and request.method == "GET"):
        tok = request.cookies.get(COOKIE, "")
        if not tok or not hmac.compare_digest(tok, _token()):
            if p.startswith("/api/"):
                return JSONResponse({"detail": "não autenticado"}, status_code=401)
            return RedirectResponse("/login")
        if p.startswith(IA_PROTECTED) and not settings.ia_token_ok(request.cookies.get(IA_COOKIE, "")):
            return JSONResponse({"detail": "área de IA bloqueada", "ia_bloqueada": True}, status_code=403)
    resp = await call_next(request)
    if p.startswith("/static/") or p in ("/", "/login"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"   # navegador sempre pega o front atualizado
    return resp


@app.get("/login")
def login_page():
    return FileResponse(STATIC / "login.html")


@app.post("/api/login")
async def login(req: Request):
    body = await req.json()
    if not settings.check_password(body.get("senha", "")):
        time.sleep(1)
        raise HTTPException(401, "senha incorreta")
    db.audit("login", req.client.host if req.client else "")
    r = JSONResponse({"ok": True})
    r.set_cookie(COOKIE, _token(), httponly=True, samesite="lax", max_age=12 * 3600)
    return r


@app.post("/api/logout")
def logout():
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE)
    return r


@app.post("/api/aba/ping")
async def aba_ping(req: Request):
    from . import abas
    try:
        b = json.loads((await req.body()) or b"{}")
    except ValueError:
        b = {}
    abas.ping(b.get("id"), b.get("oculta"))
    return {"ok": True}


@app.post("/api/aba/fechar")
async def aba_fechar(req: Request):
    from . import abas
    try:
        b = json.loads((await req.body()) or b"{}")
    except ValueError:
        b = {}
    abas.fechar(b.get("id"))
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


def _slug(s):
    s = unicodedata.normalize("NFKD", s.lower())
    s = re.sub(r"[^a-z0-9]+", "_", "".join(c for c in s if not unicodedata.combining(c))).strip("_")
    return s[:40] or "item"


def _unique(prefix, exists):
    base, i = prefix, 2
    while exists(prefix):
        prefix = f"{base}_{i}"
        i += 1
    return prefix


# ===================== logo da escola =====================
def _logo_path():
    return config.path("data/logo.png")


@app.get("/api/logo")
def logo_get():
    p = _logo_path()
    if not p.exists():
        raise HTTPException(404, "sem logo")
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "no-cache"})


@app.post("/api/logo")
async def logo_post(arquivo: UploadFile = File(...)):
    import cv2
    import numpy as np
    dados = await arquivo.read()
    if len(dados) > 5 * 1024 * 1024:
        raise HTTPException(400, "Imagem grande demais (máximo 5 MB).")
    img = cv2.imdecode(np.frombuffer(dados, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise HTTPException(400, "Envie uma imagem PNG, JPG ou WEBP.")
    h, w = img.shape[:2]
    k = min(1.0, 512 / max(h, w))
    if k < 1:
        img = cv2.resize(img, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_AREA)
    p = _logo_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(p), img)  # regrava como PNG limpo (sem metadados nem scripts)
    settings.put("geral", {"logo_v": int(time.time())})
    db.audit("logo", "logo da escola atualizada")
    return {"ok": True}


@app.delete("/api/logo")
def logo_del():
    p = _logo_path()
    if p.exists():
        p.unlink()
    settings.put("geral", {"logo_v": None})
    db.audit("logo", "logo da escola removida")
    return {"ok": True}


# ===================== catálogo / KPIs =====================
@app.get("/api/catalog")
def get_catalog():
    from .detect import RANGES
    return {**catalog.public(), "alcances": {k: v["nome"] for k, v in RANGES.items()}}


@app.get("/api/kpis")
def kpis():
    day = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    a = db.q("SELECT status, stage, COUNT(*) n FROM alerts WHERE ts>=? AND severity<>'tecnica' GROUP BY status, stage", (day,))
    ac = db.q("SELECT result, wa_status, sentido, COUNT(*) n FROM access_events WHERE ts>=? GROUP BY result, wa_status, sentido", (day,))
    tot = lambda rows, f: sum(r["n"] for r in rows if f(r))  # noqa: E731
    cams = db.cameras()
    g, ia, wa = settings.get("geral"), settings.get("ia"), settings.get("whatsapp")
    return {
        "escola": g.get("escola"), "modo_sombra": bool(g.get("modo_sombra", True)),
        "senha_padrao": bool(settings.auth().get("padrao")),
        "marca": g.get("marca", "dynamicschool.ai"), "logo_v": g.get("logo_v") if _logo_path().exists() else None, "video_pre_s": g.get("video_pre_s", 8), "video_pos_s": g.get("video_pos_s", 6), "senha_ia_padrao": bool(settings.auth().get("ia_padrao")),
        "ia": bool(ia.get("habilitada")), "ia_chave": bool(ia.get("api_key")),
        "asr": bool(settings.get("asr").get("habilitada")), "whatsapp_modo": wa.get("modo"),
        "mensageria": settings.get("mensageria"), "telegram": telegram.STATUS.get("estado"),
        "alertas_hoje": tot(a, lambda r: True), "pendentes": tot(a, lambda r: r["status"] == "pendente"),
        "confirmados": tot(a, lambda r: r["status"] == "confirmado"),
        "descartados": tot(a, lambda r: r["status"] in ("descartado", "descartado_ia")),
        "vlm_confirmou": tot(a, lambda r: r["stage"] == "vlm_confirmou"),
        "vlm_descartou": tot(a, lambda r: r["stage"] == "vlm_descartou"),
        "acessos_hoje": tot(ac, lambda r: True),
        "entradas": tot(ac, lambda r: r["sentido"] != "saida" and r["result"] != "nao_identificado"),
        "saidas": tot(ac, lambda r: r["sentido"] == "saida" and r["result"] != "nao_identificado"),
        "acessos_reconhecidos": tot(ac, lambda r: r["result"] != "nao_identificado"),
        "acessos_validados": tot(ac, lambda r: r["result"] in ("validado", "liberado", "duplicado")),
        "avisos_enviados": tot(ac, lambda r: r["wa_status"] in ("simulado", "enviada", "entregue", "lida")),
        "acessos_acao": tot(ac, lambda r: r["result"] in ("retido", "retido_sem_camera") or r["wa_status"] == "falhou"),
        "wa_falhas": tot(ac, lambda r: r["wa_status"] == "falhou"),
        "alunos": db.q("SELECT COUNT(*) n FROM students WHERE COALESCE(ativo,1)=1", one=True)["n"],
        "cams_total": sum(1 for c in cams if c["enabled"]),
        "cams_online": sum(1 for w in WORKERS.values() if w.status.get("video") == "online"),
        "audio_autorizado": sum(1 for c in cams if c["enabled"] and c["audio"]),
        "audio_ativo": sum(1 for w in WORKERS.values() if w.status.get("audio") == "ativo"),
        "terminais": len(db.devices(only_enabled=True)),
        "terminais_online": sum(1 for p in controlid.POLLERS.values() if p.status == "online"),
        "motor": ENGINE["status"], "transcricao": ASR_STATUS,
    }


# ===================== alertas =====================
@app.get("/api/fontes")
def fontes():
    """Todas as fontes ligadas (câmeras e terminais) com o que está acontecendo em cada uma agora e hoje."""
    day = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    stats = {r["camera_id"]: r for r in db.q(
        "SELECT camera_id, COUNT(*) n, SUM(status='pendente') pend, MAX(ts) ult FROM alerts "
        "WHERE ts>=? AND severity<>'tecnica' GROUP BY camera_id", (day,))}
    last = {}
    for r in db.q("SELECT camera_id, title, ts, severity, status FROM alerts WHERE ts>=? AND severity<>'tecnica' "
                  "ORDER BY ts DESC", (day,)):
        last.setdefault(r["camera_id"], r)
    out = []
    for c in db.cameras():
        if not c["enabled"]:
            continue
        w = WORKERS.get(c["id"])
        st = dict(w.status) if w else {}
        on = [a for a, v in (c.get("analytics") or {}).items() if v.get("on") and a in catalog.BY_ID]
        kind = sources.parse(c["source"])["kind"]
        s_ = stats.get(c["id"]) or {}
        out.append({
            "id": c["id"], "nome": c["nome"], "tipo": "Imagem (upload)" if sources.is_image(c["source"]) else {"webcam": "Webcam do Mac", "file": "Vídeo (upload)"}.get(kind, "Câmera RTSP"),
            "video": st.get("video", "parada"), "audio": st.get("audio") if c.get("audio") else None,
            "pessoas": st.get("pessoas"), "ultima_fala": st.get("ultima_fala"),
            "analiticos": [catalog.BY_ID[a]["nome"] for a in on],
            "alertas_hoje": s_.get("n", 0), "pendentes": s_.get("pend", 0) or 0, "ultimo": last.get(c["id"]),
        })
    for d in db.devices():
        if not d["enabled"]:
            continue
        p = controlid.POLLERS.get(d["id"])
        stt = p.status if p else {}
        n = db.q("SELECT COUNT(*) n, MAX(ts) ult FROM access_events WHERE ts>=? AND device_name=?", (day, d["nome"]))[0]
        out.append({"id": d["id"], "nome": d["nome"], "tipo": "Terminal facial " + ("de entrada" if d.get("sentido") == "entrada" else "de saída"),
                    "video": (stt.get("estado") if isinstance(stt, dict) else str(stt)) or "parado", "terminal": True,
                    "acessos_hoje": n["n"] or 0, "ultimo_acesso": n["ult"]})
    return out


@app.get("/api/alerts")
def list_alerts(limit: int = 300, camera: str = ""):
    if camera:
        rows = db.q("SELECT * FROM alerts WHERE camera_id=? ORDER BY ts DESC LIMIT ?", (camera, limit))
    else:
        rows = db.q("SELECT * FROM alerts ORDER BY ts DESC LIMIT ?", (limit,))
    for r in rows:
        r["detail"] = json.loads(r["detail"] or "{}")
        r["evidence"] = json.loads(r["evidence"] or "[]")
    return rows


@app.post("/api/alerts/{aid}/decision")
async def decide(aid: int, req: Request):
    body = await req.json()
    dec = body.get("decision")
    if dec not in ("confirmado", "descartado", "encaminhado", "pendente"):
        raise HTTPException(400, "decisão inválida")
    db.x("UPDATE alerts SET status=?, decision_ts=?, decision_note=? WHERE id=?",
         (dec, time.time(), (body.get("nota") or "")[:500], aid))
    db.audit("decisao_alerta", f"#{aid} -> {dec}")
    telegram.refresh_alert(aid)               # quem está no Telegram vê a decisão e os botões somem
    return {"ok": True}


@app.post("/api/alerts/{aid}/ia")
def analyze_now(aid: int):
    if not settings.get("ia").get("api_key") and settings.get("ia").get("provedor") == "nuvem":
        raise HTTPException(400, "Configure a chave da API em Inteligência artificial.")
    if not vlm.submit(aid, force=True):
        raise HTTPException(503, "fila da IA cheia, tente de novo")
    db.audit("ia_manual", f"#{aid}")
    return {"ok": True}


@app.get("/api/evidence/{name}")
def evidence(name: str):
    if "/" in name or ".." in name:
        raise HTTPException(400)
    p = evid_dir() / name
    if not p.exists():
        raise HTTPException(404, "evidência expirada")
    return FileResponse(p)


# ===================== acesso =====================
@app.get("/api/access")
def list_access(limit: int = 200):
    rows = db.q("SELECT * FROM access_events ORDER BY ts DESC LIMIT ?", (limit,))
    if rows:
        ids = [r["id"] for r in rows]
        msgs = {}
        for m in db.q(f"SELECT * FROM messages WHERE access_id IN ({','.join('?' * len(ids))}) ORDER BY ts", tuple(ids)):
            msgs.setdefault(m["access_id"], []).append(m)
        for r in rows:
            r["mensagens"] = msgs.get(r["id"], [])
    return rows


@app.post("/api/access/{aid}/action")
async def access_action(aid: int, req: Request):
    body = await req.json()
    if not access.action(aid, body.get("action")):
        raise HTTPException(400, "ação inválida")
    db.audit("acao_acesso", f"#{aid} -> {body.get('action')}")
    return {"ok": True}


@app.get("/api/messages")
def list_messages(limit: int = 100):
    return db.q("SELECT * FROM messages ORDER BY ts DESC LIMIT ?", (limit,))


# ===================== câmeras =====================
@app.get("/api/cameras")
def list_cameras():
    out = []
    for c in db.cameras():
        w = WORKERS.get(c["id"])
        st = dict(w.status) if w else {"video": "desativada" if not c["enabled"] else "parada",
                                       "audio": "desligado por política" if not c["audio"] else "parado"}
        c["status"] = st
        c["source_mask"] = mask(c["source"])
        out.append(c)
    return out


def _validate_cam(body):
    if not body.get("nome") or not body.get("source"):
        raise HTTPException(400, "Nome e endereço RTSP são obrigatórios.")
    an = body.get("analytics") or {}
    for aid in list(an):
        if aid not in catalog.BY_ID:
            an.pop(aid)
        elif an[aid].get("vlm") not in ("off", "auto", "manual"):
            an[aid]["vlm"] = catalog.BY_ID[aid]["vlm_padrao"]
    body["analytics"] = an
    body["fps"] = max(1.0, min(15.0, float(body.get("fps") or 4)))
    from .detect import RANGES
    if body.get("alcance") not in RANGES:
        body["alcance"] = "normal"
    if body.get("detector_pessoas") not in ("yolo", "rfdetr"):
        body["detector_pessoas"] = "yolo"
    return body


@app.post("/api/cameras")
async def create_camera(req: Request):
    body = _validate_cam(await req.json())
    body["id"] = _unique("cam_" + _slug(body["nome"]), lambda i: db.camera(i) is not None)
    if not body["analytics"]:
        body["analytics"] = catalog.default_config()
    db.save_camera(body)
    db.audit("camera_criada", body["id"])
    supervisor.reload_camera(body["id"])
    return db.camera(body["id"])


@app.put("/api/cameras/{cid}")
async def update_camera(cid: str, req: Request):
    old = db.camera(cid)
    if not old:
        raise HTTPException(404)
    body = _validate_cam({**old, **(await req.json()), "id": cid})
    if body["source"].startswith("rtsp://***@"):
        body["source"] = old["source"]
    db.save_camera(body)
    db.audit("camera_alterada", cid)
    supervisor.reload_camera(cid)
    return db.camera(cid)


@app.delete("/api/cameras/{cid}")
def delete_camera(cid: str):
    supervisor.stop_camera(cid)
    db.x("DELETE FROM cameras WHERE id=?", (cid,))
    db.audit("camera_removida", cid)
    return {"ok": True}


@app.get("/api/av/devices")
def av_devices(todos: int = 0):
    """Câmeras e microfones físicos do Mac (para usar a webcam e o microfone como câmera de teste)."""
    return sources.list_av_devices(bool(todos))


def _test_webcam(src):
    import cv2
    import numpy as np
    p = sources.parse(src)
    out = {"ok": False, "video": None, "audio": None, "imagem": None, "aviso": ""}
    frame = None
    for w in list(WORKERS.values()):          # webcam já em uso pelo sistema: usa o quadro dela (abrir de novo trava no Mac)
        wp = sources.parse(w.src)
        if wp["kind"] == "webcam" and wp["video"] == p["video"] and w._latest and time.time() - w._latest[0] < 3:
            frame = w._latest[1].copy()
            out["aviso"] = "Webcam já em uso pelo sistema: imagem tirada da câmera ao vivo."
            break
    if frame is None:
        cap = sources.open_video(src)
        for _ in range(20):                   # a webcam leva alguns quadros para ajustar a exposição
            ok, fr = cap.read()
            if ok:
                frame = fr
        cap.release()
    if frame is None:
        out["erro"] = ("Não abriu a webcam. No Mac: Ajustes do Sistema › Privacidade e Segurança › Câmera › "
                       "libere o Terminal (ou o app que roda o sistema). Se o sistema já está usando a webcam, teste pelo ao vivo.")
        return out
    h, w = frame.shape[:2]
    out.update(ok=True, video=f"webcam {w}x{h}")
    ok, buf = cv2.imencode(".jpg", cv2.resize(frame, (960, int(h * 960 / w))))
    out["imagem"] = "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode()
    inp = sources.ffmpeg_audio_input(src)
    if inp and shutil.which("ffmpeg"):
        try:
            r = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", *inp, "-t", "1.5", "-ac", "1", "-ar", "16000",
                                "-f", "s16le", "-"], capture_output=True, timeout=15)
            pcm = np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0
            if len(pcm):
                db = 20 * np.log10(np.sqrt(np.mean(pcm ** 2)) + 1e-9)
                out["audio"] = f"microfone {p['mic']}, {db:.0f} dBFS agora"
            else:
                out["aviso"] = ("Microfone sem som. No Mac: Ajustes do Sistema › Privacidade e Segurança › Microfone › "
                                "libere o Terminal.")
        except subprocess.TimeoutExpired:
            out["aviso"] = "Microfone não respondeu."
    return out


@app.post("/api/midias")
async def upload_midia(arquivo: UploadFile = File(...)):
    """Upload de vídeo ou imagem para usar como fonte de uma câmera (testar analíticos sem câmera)."""
    from pathlib import Path as _P
    nome = _P(arquivo.filename or "arquivo").name
    ext = _P(nome).suffix.lower()
    if ext not in sources.VIDEO_EXT | sources.IMAGE_EXT:
        raise HTTPException(400, "Formato não aceito. Use vídeo (mp4, mov, avi, mkv, webm) ou imagem (jpg, png, webp).")
    pasta = config.path("data/midias")
    pasta.mkdir(parents=True, exist_ok=True)
    base = re.sub(r"[^\w-]+", "_", _P(nome).stem)[:40].strip("_") or "midia"
    rel = f"data/midias/{base}_{int(time.time())}{ext}"
    destino = config.path(rel)
    total, limite = 0, 2 * 1024 ** 3
    with open(destino, "wb") as fh:
        while chunk := await arquivo.read(1024 * 1024):
            total += len(chunk)
            if total > limite:
                fh.close()
                destino.unlink(missing_ok=True)
                raise HTTPException(400, "Arquivo maior que 2 GB.")
            fh.write(chunk)
    tipo = "imagem" if ext in sources.IMAGE_EXT else "video"
    tem_audio = False
    if tipo == "video" and shutil.which("ffprobe"):
        pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type",
                             "-of", "csv=p=0", str(destino)], capture_output=True, text=True, timeout=20)
        tem_audio = "audio" in pr.stdout
    db.audit("upload_midia", f"{nome} -> {rel}")
    return {"source": rel, "nome": nome, "tipo": tipo, "audio": tem_audio, "mb": round(total / 1024 ** 2, 1)}


@app.post("/api/cameras/test")
async def test_camera(req: Request):
    body = await req.json()
    src = (body.get("source") or "").strip()
    if src.startswith("webcam:"):
        return _test_webcam(src)
    if body.get("id") and src.startswith("rtsp://***@"):
        src = (db.camera(body["id"]) or {}).get("source", src)
    if not src:
        raise HTTPException(400, "Informe o endereço RTSP.")
    if not shutil.which("ffprobe"):
        raise HTTPException(500, "ffprobe não encontrado: brew install ffmpeg")
    rtsp = src.startswith("rtsp")
    path = src if rtsp else str(config.path(src))
    opt = ["-rtsp_transport", "tcp", "-timeout", "8000000"] if rtsp else []
    try:
        pr = subprocess.run(["ffprobe", "-v", "error", *opt, "-show_entries",
                             "stream=codec_type,codec_name,width,height,sample_rate", "-of", "json", path],
                            capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        return {"ok": False, "erro": "Tempo esgotado: confira IP, porta e se a câmera está na mesma rede."}
    if pr.returncode != 0:
        return {"ok": False, "erro": (pr.stderr.strip().splitlines() or ["falha"])[-1][:200]}
    streams = json.loads(pr.stdout or "{}").get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    img = None
    try:
        fr = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", *opt, "-i", path, "-frames:v", "1",
                             "-vf", "scale=960:-2", "-f", "image2", "-vcodec", "mjpeg", "pipe:1"],
                            capture_output=True, timeout=20)
        if fr.stdout:
            img = "data:image/jpeg;base64," + base64.b64encode(fr.stdout).decode()
    except subprocess.TimeoutExpired:
        pass
    return {"ok": bool(v), "video": f"{v.get('codec_name')} {v.get('width')}x{v.get('height')}" if v else None,
            "audio": f"{a.get('codec_name')} {a.get('sample_rate')} Hz" if a else None, "imagem": img,
            "aviso": "Resolução alta: prefira o substream." if v and int(v.get("width") or 0) > 1920 else ""}


@app.post("/api/cameras/{cid}/escuta_teste")
def escuta_teste(cid: str):
    """Pega os últimos 20 s do microfone da câmera e mostra o que a transcrição entende, com e sem limpeza."""
    import wave
    import numpy as np
    w = WORKERS.get(cid)
    aw = getattr(w, "audio", None) if w else None
    if aw is None or w.status.get("audio") != "ativo":
        raise HTTPException(400, "Esta câmera não está com áudio ativo. Confira se o áudio está autorizado e chegando.")
    raw = aw.clip(20)
    if not raw or len(raw) < 16000 * 2 * 3:
        raise HTTPException(400, "Ainda não há áudio suficiente. Espere uns 20 segundos e tente de novo.")
    pcm = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    clean = audio_mod.clean_audio(pcm)

    def save(name, x):
        with wave.open(str(evid_dir() / name), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(16000)
            f.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
        return f"/api/evidence/{name}?t={int(time.time())}"

    safe = re.sub(r"[^\w-]", "_", cid)
    hints = [o for o, _ in aw.kws]
    t0 = time.time()
    t_raw, c_raw = audio_mod.transcribe(pcm, hints, clean=False)
    t_clean, c_clean = audio_mod.transcribe(pcm, hints, clean=True)
    rms = float(np.sqrt(np.mean(pcm ** 2)) + 1e-9)
    peak = float(np.max(np.abs(pcm)) + 1e-9)
    dica = []
    if 20 * np.log10(rms) < -45:
        dica.append("Áudio muito baixo: aumente o volume de entrada na câmera.")
    if 20 * np.log10(peak) > -1:
        dica.append("Áudio estourando: diminua o volume de entrada na câmera.")
    info = audio_mod.probe_audio(w.src) or {}
    if str(info.get("sample_rate", "")) in ("8000", "8k") or str(info.get("codec", "")).startswith("pcm_"):
        dica.append("A câmera manda áudio de telefone (8 kHz). Troque o codec para AAC 16 kHz ou mais nas configurações dela.")
    return {"original": {"audio": save(f"teste_{safe}_original.wav", pcm), "texto": t_raw, "confianca": c_raw},
            "limpo": {"audio": save(f"teste_{safe}_limpo.wav", clean), "texto": t_clean, "confianca": c_clean},
            "modelo": settings.get("asr").get("modelo"), "segundos": round(len(pcm) / 16000, 1),
            "nivel_dbfs": round(20 * np.log10(rms), 1), "pico_dbfs": round(20 * np.log10(peak), 1),
            "codec": info, "dicas": dica, "ms": int((time.time() - t0) * 1000)}


@app.get("/api/cameras/{cid}/snapshot.jpg")
def snapshot(cid: str):
    w = WORKERS.get(cid)
    if not w or not w.jpeg:
        raise HTTPException(404)
    return Response(w.jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# ===================== terminais =====================
@app.get("/api/devices")
def list_devices():
    out = []
    for d in db.devices():
        p = controlid.POLLERS.get(d["id"])
        d["status"] = p.status if p else ("desativado" if not d["enabled"] else "parado")
        d["password"] = "••••" if d.get("password") else ""
        out.append(d)
    return out


def _validate_dev(body):
    if not body.get("nome") or not body.get("host"):
        raise HTTPException(400, "Nome e endereço do terminal são obrigatórios.")
    h = body["host"].strip()
    body["host"] = h if h.startswith("http") else "http://" + h
    if body.get("sentido") not in ("entrada", "saida"):
        body["sentido"] = "entrada"
    return body


@app.post("/api/devices")
async def create_device(req: Request):
    body = _validate_dev(await req.json())
    body["id"] = _unique("term_" + _slug(body["nome"]), lambda i: db.device(i) is not None)
    db.save_device(body)
    db.audit("terminal_criado", body["id"])
    supervisor.reload_device(body["id"])
    return {"ok": True, "id": body["id"]}


@app.put("/api/devices/{did}")
async def update_device(did: str, req: Request):
    old = db.device(did)
    if not old:
        raise HTTPException(404)
    body = await req.json()
    if body.get("password", "").startswith("••••"):
        body["password"] = old["password"]
    body = _validate_dev({**old, **body, "id": did})
    db.save_device(body)
    db.audit("terminal_alterado", did)
    supervisor.reload_device(did)
    return {"ok": True}


@app.delete("/api/devices/{did}")
def delete_device(did: str):
    supervisor.stop_device(did)
    db.x("DELETE FROM devices WHERE id=?", (did,))
    db.audit("terminal_removido", did)
    return {"ok": True}


@app.post("/api/devices/test")
async def test_device(req: Request):
    b = await req.json()
    pw = b.get("password", "")
    if pw.startswith("••••") and b.get("id"):
        pw = (db.device(b["id"]) or {}).get("password", "")
    host = b.get("host", "").strip()
    host = host if host.startswith("http") else "http://" + host
    try:
        return controlid.test_device(host, b.get("login", "admin"), pw)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "erro": str(e)[:200]}


# ===================== alunos =====================
@app.get("/api/students")
def list_students():
    rows = db.q("SELECT * FROM students ORDER BY turma, nome")
    for r in rows:
        r["link_telegram"] = telegram.link(r.get("vinculo"))
        r["telegram_vinculados"] = int(bool(r.get("tg_chat1"))) + int(bool(r.get("tg_chat2")))
    return rows


@app.post("/api/students/{uid}/telegram")
async def student_telegram(uid: str, req: Request):
    """acao: novo_codigo (invalida o link antigo) | desvincular (remove os chats do Telegram)."""
    b = await req.json()
    if b.get("acao") == "novo_codigo":
        db.x("UPDATE students SET vinculo=? WHERE user_id=?", ("A" + telegram.new_code(), uid))
    elif b.get("acao") == "desvincular":
        db.x("UPDATE students SET tg_chat1=NULL, tg_chat2=NULL WHERE user_id=?", (uid,))
    else:
        raise HTTPException(400, "ação inválida")
    db.audit("telegram_aluno", f"{uid} -> {b.get('acao')}")
    return {"ok": True}


@app.post("/api/students")
async def save_student(req: Request):
    b = await req.json()
    if not str(b.get("user_id", "")).strip() or not b.get("nome"):
        raise HTTPException(400, "ID no terminal e nome são obrigatórios.")
    db.save_student(b)
    db.audit("aluno_salvo", b["user_id"])
    return {"ok": True}


@app.delete("/api/students/{uid}")
def delete_student(uid: str):
    db.x("DELETE FROM students WHERE user_id=?", (uid,))
    db.audit("aluno_removido", uid)
    return {"ok": True}


@app.post("/api/students/import")
async def import_students(req: Request):
    b = await req.json()
    n = db.import_students_csv(b.get("csv", ""))
    db.audit("alunos_importados", n)
    return {"ok": True, "importados": n}


@app.get("/api/students/export.csv")
def export_students():
    return Response(db.export_students_csv(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=alunos.csv"})


# ===================== configurações =====================
SECTIONS = ("geral", "ia", "asr", "mensageria", "whatsapp", "telegram", "acesso", "motor")


@app.get("/api/settings/{section}")
def get_settings(section: str):
    if section not in SECTIONS:
        raise HTTPException(404)
    return settings.masked(section)


@app.put("/api/settings/{section}")
async def put_settings(section: str, req: Request):
    if section not in SECTIONS:
        raise HTTPException(404)
    settings.put(section, await req.json())
    return settings.masked(section)


@app.post("/api/settings/ia/test")
def test_ia():
    return vlm.test_connection()


@app.get("/api/ia/status")
def ia_status(request: Request):
    return {"desbloqueada": settings.ia_token_ok(request.cookies.get(IA_COOKIE, "")),
            "senha_padrao": bool(settings.auth().get("ia_padrao"))}


@app.post("/api/ia/desbloquear")
async def ia_unlock(req: Request):
    b = await req.json()
    if not settings.check_ia_password(b.get("senha", "")):
        time.sleep(1)
        db.audit("ia_senha_errada", req.client.host if req.client else "")
        raise HTTPException(401, "senha da IA incorreta")
    db.audit("ia_desbloqueada", req.client.host if req.client else "")
    r = JSONResponse({"ok": True})
    r.set_cookie(IA_COOKIE, settings.ia_token(), httponly=True, samesite="lax", max_age=settings.IA_UNLOCK_S)
    return r


@app.post("/api/ia/bloquear")
def ia_lock():
    r = JSONResponse({"ok": True})
    r.delete_cookie(IA_COOKIE)
    return r


@app.post("/api/ia/senha")
async def ia_change_password(req: Request):
    b = await req.json()
    if not settings.check_ia_password(b.get("atual", "")):
        raise HTTPException(400, "Senha atual da IA incorreta.")
    if len(b.get("nova", "")) < 6:
        raise HTTPException(400, "A nova senha precisa ter ao menos 6 caracteres.")
    settings.set_ia_password(b["nova"])
    r = JSONResponse({"ok": True})
    r.set_cookie(IA_COOKIE, settings.ia_token(), httponly=True, samesite="lax", max_age=settings.IA_UNLOCK_S)
    return r


@app.get("/api/telegram/status")
def tg_status():
    cfg = settings.get("telegram")
    return {**telegram.STATUS, "bot": cfg.get("bot_username") or telegram.STATUS.get("bot"),
            "link_equipe": telegram.link(cfg.get("codigo_equipe")) if cfg.get("codigo_equipe") else "",
            "equipe": len(cfg.get("equipe_chat_ids") or []),
            "familias": db.q("SELECT COUNT(*) n FROM students WHERE tg_chat1 IS NOT NULL OR tg_chat2 IS NOT NULL", one=True)["n"]}


@app.post("/api/telegram/test")
async def tg_test(req: Request):
    b = await req.json()
    try:
        me = telegram.get_me()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "erro": f"Token inválido ou sem internet: {str(e)[:150]}"}
    if me.get("username"):
        settings.put("telegram", {"bot_username": me["username"]})
    telegram.team_code()
    sent = 0
    for c in ([b["chat_id"]] if b.get("chat_id") else settings.get("telegram").get("equipe_chat_ids") or []):
        st, _ = telegram.send(c, f"Teste do {settings.get('geral').get('marca', 'dynamicschool.ai')}: canal funcionando.", tipo="teste")
        sent += st == "enviada"
    return {"ok": True, "bot": me.get("username"), "enviados": sent}


@app.post("/api/telegram/equipe/remover")
async def tg_remove_staff(req: Request):
    b = await req.json()
    eq = [c for c in settings.get("telegram").get("equipe_chat_ids", []) if str(c) != str(b.get("chat_id"))]
    settings.put("telegram", {"equipe_chat_ids": eq})
    return {"ok": True}


@app.post("/api/settings/whatsapp/test")
async def test_wa(req: Request):
    b = await req.json()
    st, det = whatsapp.send_template(b.get("telefone", ""), settings.get("whatsapp").get("template_entrada"),
                                     ["Teste", time.strftime("%Hh%M")],
                                     f"Olá! Informamos que Teste chegou à escola às {time.strftime('%Hh%M')}.",
                                     tipo="teste")
    return {"status": st, "detalhe": det}


@app.post("/api/settings/senha")
async def change_password(req: Request):
    b = await req.json()
    if not settings.check_password(b.get("atual", "")):
        raise HTTPException(400, "Senha atual incorreta.")
    if len(b.get("nova", "")) < 8:
        raise HTTPException(400, "A nova senha precisa ter ao menos 8 caracteres.")
    settings.set_password(b["nova"])
    r = JSONResponse({"ok": True})
    r.set_cookie(COOKIE, _token(), httponly=True, samesite="lax", max_age=12 * 3600)
    return r


@app.get("/api/audit")
def audit_log(limit: int = 200):
    return db.q("SELECT * FROM audit ORDER BY ts DESC LIMIT ?", (limit,))


# ===================== integrações externas (sem login) =====================
@app.post("/api/notifications/dao")
async def cid_dao(req: Request):
    controlid.monitor_dao(await req.json(), req.client.host if req.client else None)
    return {}


@app.post("/api/notifications/catra_event")
async def cid_catra(req: Request):
    controlid.monitor_catra(await req.json(), req.client.host if req.client else None)
    return {}


@app.post("/api/notifications/{other}")
async def cid_other(other: str):
    return {}


@app.get("/api/whatsapp/webhook")
def wa_verify(request: Request):
    p = request.query_params
    if p.get("hub.verify_token") == settings.get("whatsapp").get("verify_token"):
        return PlainTextResponse(p.get("hub.challenge", ""))
    raise HTTPException(403)


@app.post("/api/whatsapp/webhook")
async def wa_webhook(req: Request):
    body = await req.json()
    for e in body.get("entry", []):
        for ch in e.get("changes", []):
            for s in ch.get("value", {}).get("statuses", []):
                whatsapp.update_status(s.get("id"), s.get("status"), (s.get("errors") or [{}])[0].get("title", ""))
    return {}
