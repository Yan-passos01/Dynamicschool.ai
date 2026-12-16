"""Etapa 2: a IA confirma ou descarta o que a heurística disparou (API compatível com OpenAI chat/completions).

  IA de vídeo          quadros JPEG (image_url em base64)
  IA de áudio          trecho WAV 16 kHz mono (input_audio)
  IA de vídeo + áudio  os dois juntos, para alertas com vídeo e áudio
"""
import base64
import json
import logging
import queue
import re
import threading
import time
from collections import deque

import requests

from . import catalog, db, settings
from .alerts import evid_dir

log = logging.getLogger("ia")
_q: "queue.Queue" = queue.Queue(maxsize=100)
_pending: set = set()
_calls = deque()
_lock = threading.Lock()

BASE = ("Você revisa alertas de segurança de uma escola. Responda SOMENTE com um JSON válido, sem texto fora dele: "
        '{"confirmado": true ou false, "confianca": número de 0 a 1, "motivo": "frase curta em português", '
        '"descricao": "o que acontece, em até 2 frases"}. '
        "Descreva só o que é visível ou audível. Não identifique pessoas, não atribua culpa, não infira emoções, "
        "idade exata ou intenção. Em dúvida, confirmado=false.")

VIDEO = {
    "briga": "Os quadros mostram agressão física real (socos, empurrões fortes, chutes, puxões)? Brincadeira, esporte, abraço ou dança NÃO contam.",
    "cerco": "Os quadros mostram uma pessoa cercada por um grupo de forma intimidadora (encurralada, sem conseguir sair)? Rodinha de conversa NÃO conta.",
    "perseguicao": "Os quadros mostram uma pessoa perseguindo outra de forma hostil? Brincadeira de pega-pega ou esporte NÃO contam.",
    "queda": "Os quadros mostram uma pessoa que caiu e está no chão? Sentar, deitar de propósito ou abaixar para pegar algo NÃO contam.",
    "objeto_perigoso": "Há uma faca, arma, tesoura grande ou objeto usado de forma ameaçadora nos quadros? Material escolar comum, guarda-chuva ou celular NÃO contam.",
    "zona_restrita": "Há uma pessoa dentro da área restrita marcada? Considere só a presença.",
    "fora_horario": "Há pessoas no ambiente? Diga se parecem equipe de limpeza/manutenção (uniforme, carrinho, ferramentas); se sim, confirmado=false.",
    "saida_desacompanhada": "Há uma pessoa sozinha na saída/portão, sem nenhum adulto por perto? Considere só o que é visível.",
    "area_reservada": "Há duas pessoas numa área reservada? Descreva de forma neutra, sem acusar ninguém. Confirme só a presença.",
    "aglomeracao": "Há aglomeração ou empurra-empurra que represente risco? Fila organizada NÃO conta.",
    "isolamento": "Há uma pessoa sozinha e parada no ambiente? Descreva de forma neutra.",
    "fumo": "Alguém está fumando, usando cigarro eletrônico (vape) ou soltando fumaça? Comer, beber ou levar a mão ao rosto NÃO contam.",
    "celular": "Há alunos usando celular durante a aula? Diga quantos, sem identificar ninguém.",
    "acesso_divergente": "Quantas pessoas atravessam o portão nos quadros? Responda em descricao.",
}
AUDIO = {
    "ameaca_verbal": "Ouça o trecho (sala de aula). Há ameaça, humilhação, insulto direcionado a alguém ou coerção? "
                     "Palavrão solto, brincadeira evidente entre colegas, aula expositiva ou menção a temas (política, religião etc.) NÃO contam. "
                     'Inclua também "transcricao" com as falas relevantes.',
    "som_alto": "Ouça o trecho. O barulho parece de agressão, queda de pessoa, quebra de objeto, estouro ou pedido de socorro? "
                "Barulho comum de sala (cadeira arrastando, porta, risadas, material caindo) NÃO conta. "
                'Inclua também "transcricao" com as falas relevantes, se houver.',
    "palavra_chave": "Ouça o trecho. A palavra ou frase de alerta foi dita de verdade, num contexto de risco ou pedido de ajuda? "
                     "Brincadeira evidente, leitura em aula ou música NÃO contam. "
                     'Inclua também "transcricao" com as falas relevantes.',
    "gritaria": "Ouça o trecho. Há gritos de briga, pânico, socorro ou agressão? Barulho de recreio, comemoração ou música NÃO contam. "
                'Inclua também "transcricao" com as falas relevantes, se houver.',
}
OMNI = ("Analise os quadros E o áudio juntos. Há uma briga ou agressão real (física ou verbal)? "
        "Brincadeira, esporte ou aula NÃO contam. Inclua também \"transcricao\" com as falas relevantes.")


def submit(alert_id, force=False):
    cfg = settings.get("ia")
    if not cfg.get("habilitada") and not force:
        return False
    with _lock:
        if alert_id in _pending:
            return True
        _pending.add(alert_id)
    try:
        _q.put_nowait(alert_id)
    except queue.Full:
        _pending.discard(alert_id)
        db.x("UPDATE alerts SET stage='vlm_erro', vlm_reason='fila da IA cheia' WHERE id=?", (alert_id,))
        return False
    db.x("UPDATE alerts SET stage='vlm_analisando' WHERE id=?", (alert_id,))
    return True


def _b64(path):
    return base64.b64encode(path.read_bytes()).decode()


def _rate_ok(limit):
    now = time.time()
    while _calls and _calls[0] < now - 60:
        _calls.popleft()
    if len(_calls) >= limit:
        return False
    _calls.append(now)
    return True


def _headers(cfg):
    return {"Authorization": "Bearer " + str(cfg.get("api_key", "")), "Content-Type": "application/json"}


def _explain(status, text):
    if status == 401:
        return "chave da API inválida ou expirada"
    if status == 403:
        return "a chave não tem permissão para este modelo"
    if status == 404:
        return "modelo ou endereço não encontrado"
    if status == 413:
        return "pedido grande demais (reduza quadros ou segundos de áudio)"
    if status == 429:
        return "limite de uso da API atingido; tente mais tarde ou reduza o máximo por minuto"
    return f"HTTP {status}: {text[:200]}"


SYSTEM = ("Você é um revisor de alertas de segurança escolar. Responda SEMPRE em português do Brasil. "
          "Responda somente com o JSON pedido, sem explicar seu raciocínio, sem texto antes ou depois.")

SCHEMA = {"type": "object", "additionalProperties": False,
          "required": ["confirmado", "confianca", "motivo", "descricao"],
          "properties": {
              "confirmado": {"type": "boolean"},
              "confianca": {"type": "number"},
              "motivo": {"type": "string", "description": "frase curta em português do Brasil"},
              "descricao": {"type": "string", "description": "o que acontece, em até 2 frases, em português do Brasil"},
              "transcricao": {"type": "string", "description": "falas relevantes do áudio, se houver"}}}

_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)


def _final_text(data):
    """Só a resposta final. Nunca usa o raciocínio interno do modelo."""
    ch = (data.get("choices") or [{}])[0]
    m = ch.get("message") or {}
    msg = m.get("content")
    if isinstance(msg, list):
        msg = " ".join(p.get("text", "") for p in msg if isinstance(p, dict) and p.get("type", "text") == "text")
    msg = msg or ch.get("text") or ""
    msg = _THINK.sub("", msg)
    if "</think>" in msg.lower():                       # raciocínio sem tag de abertura
        msg = msg[msg.lower().rfind("</think>") + 8:]
    return msg.strip(), ch, m


def chat(cfg, model, content, timeout=None, raw=False, structured=True, max_tokens=1024):
    """Envia o pedido. Com raw=True retorna (texto, diagnóstico)."""
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    to = timeout or cfg.get("timeout_s", 60)
    body = {"model": model, "temperature": 0, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}]}
    if structured and cfg.get("saida_estruturada", True):
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "revisao_alerta", "schema": SCHEMA}}
    r = requests.post(url, timeout=to, headers=_headers(cfg), json=body)
    if r.status_code == 400 and "response_format" in body:
        body.pop("response_format")                     # modelo sem saída estruturada: segue sem ela
        r = requests.post(url, timeout=to, headers=_headers(cfg), json=body)
    if r.status_code == 400 and ("max_tokens" in r.text or "temperature" in r.text):
        body.pop("max_tokens", None)
        body.pop("temperature", None)
        r = requests.post(url, timeout=to, headers=_headers(cfg), json=body)
    if not r.ok:
        raise RuntimeError(_explain(r.status_code, r.text))
    data = r.json()
    msg, ch, m = _final_text(data)
    if not msg and ch.get("finish_reason") == "length" and max_tokens < 4096:
        return chat(cfg, model, content, timeout, raw, structured, max_tokens * 4)   # acabou o espaço pensando
    diag = {"finish_reason": ch.get("finish_reason"), "campos": sorted(m.keys()), "uso": data.get("usage"),
            "estruturada": "response_format" in body, "kb_enviados": len(json.dumps(body)) // 1024}
    return (msg, diag) if raw else msg


_EN = re.compile(r"\b(the|and|with|there|is|are|person|people|image|images|shows|user|let|analyze|wants)\b", re.I)
_PT = re.compile(r"\b(o|a|os|as|com|uma|um|pessoa|pessoas|imagem|há|não|está|são|de|do|da)\b", re.I)


def _to_pt(cfg, text):
    """Se o modelo respondeu em inglês, traduz para português (chamada curta só de texto)."""
    if not text or len(_EN.findall(text)) <= len(_PT.findall(text)):
        return text
    try:
        out = chat(cfg, cfg["modelo_video"], [{"type": "text", "text":
                   "Traduza para português do Brasil, de forma natural e curta. Responda só com a tradução:\n" + text}],
                   timeout=30, structured=False, max_tokens=300)
        return _THINK.sub("", out).strip() or text
    except Exception:  # noqa: BLE001
        return text


def _parse(text):
    """JSON quando houver; senão interpreta respostas curtas (sim/não, true/false)."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if m:
        raw = m.group(0)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            try:
                return json.loads(re.sub(r",\s*}", "}", raw.replace("'", '"')))
            except json.JSONDecodeError:
                pass
    t = (text or "").strip()
    low = t.lower()
    k = re.search(r'"?confirmado"?\s*[:=]\s*(true|false|sim|não|nao)', low)
    if k:
        ok = k.group(1) in ("true", "sim")
    elif re.match(r"^\W*(sim|yes|true)\b", low):
        ok = True
    elif re.match(r"^\W*(não|nao|no|false)\b", low):
        ok = False
    else:
        raise ValueError("resposta sem JSON nem sim/não: " + (t[:150] or "(vazia)"))
    frase = re.sub(r"^\W*(sim|não|nao|yes|no|true|false)\W*", "", t, flags=re.I)[:200]
    return {"confirmado": ok, "confianca": 0.5, "motivo": frase or ("sim" if ok else "não"), "descricao": frase}


def mosaic(paths, max_w=1280):
    """Junta os quadros numa única imagem numerada (modelos pequenos lidam melhor com 1 imagem do que com várias)."""
    import cv2
    import numpy as np
    imgs = [cv2.imread(str(p)) for p in paths]
    imgs = [i for i in imgs if i is not None]
    if not imgs:
        return None
    n = len(imgs)
    cols = 1 if n == 1 else (2 if n <= 4 else 3)
    rows = (n + cols - 1) // cols
    cw = max_w // cols
    ch = int(imgs[0].shape[0] * cw / imgs[0].shape[1])
    canvas = np.zeros((rows * ch, cols * cw, 3), np.uint8)
    for i, im in enumerate(imgs):
        r, c = divmod(i, cols)
        tile = cv2.resize(im, (cw, ch))
        cv2.rectangle(tile, (0, 0), (44, 34), (0, 0, 0), -1)
        cv2.putText(tile, str(i + 1), (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        canvas[r * ch:(r + 1) * ch, c * cw:(c + 1) * cw] = tile
    ok, buf = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return base64.b64encode(buf.tobytes()).decode() if ok else None


def build_request(alert_id, simple=False):
    """Monta o pedido do alerta. Retorna (alerta, modelo, rótulo, conteúdo)."""
    cfg = settings.get("ia")
    a = db.q("SELECT * FROM alerts WHERE id=?", (alert_id,), one=True)
    if not a:
        raise RuntimeError("alerta não encontrado")
    frames = [evid_dir() / n for n in json.loads(a["evidence"] or "[]") if (evid_dir() / n).exists()][:8]
    wav = evid_dir() / a["audio_clip"] if a["audio_clip"] and (evid_dir() / a["audio_clip"]).exists() else None
    t = a["type"]
    audio_type = catalog.info(t)[2] == "audio" if t in catalog.BY_ID or t in catalog.TECH else False

    if wav and frames and (a["sources"] == "video+audio") and cfg.get("usar_omni_na_fusao", True):
        model, prompt, label = cfg["modelo_omni"], OMNI, "IA de vídeo + áudio"
    elif audio_type and wav:
        model, prompt, label = cfg["modelo_audio"], AUDIO.get(t, AUDIO["gritaria"]), "IA de áudio"
    elif frames:
        model, prompt, label = cfg["modelo_video"], VIDEO.get(t, f"Os quadros confirmam: {catalog.info(t)[0]}?"), "IA de vídeo"
    else:
        raise RuntimeError("alerta sem quadros nem áudio salvos para a IA analisar")

    use_img = model in (cfg["modelo_video"], cfg["modelo_omni"]) and frames
    use_mosaic = use_img and (simple or cfg.get("mosaico", True))
    if simple:
        text = (prompt + "\nResponda em português começando com SIM ou NÃO, seguido de uma frase curta explicando.")
    else:
        text = BASE + "\n\n" + prompt
    if use_mosaic:
        text += f"\nA imagem é um mosaico de {len(frames)} quadros em sequência no tempo (numerados, da esquerda para a direita e de cima para baixo)."
    content = [{"type": "text", "text": text}]
    if a["transcript"] and model != cfg["modelo_video"] and not simple:
        content.append({"type": "text", "text": "Transcrição local (pode ter erros):\n" + a["transcript"][-2000:]})
    if model in (cfg["modelo_audio"], cfg["modelo_omni"]) and wav:
        content.append({"type": "input_audio", "input_audio": {"data": _b64(wav), "format": "wav"}})
    if use_mosaic:
        mos = mosaic(frames)
        if mos:
            content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + mos}})
    elif use_img:
        for f in frames:
            content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _b64(f)}})
    return a, model, label, content


def analyze(alert_id):
    cfg = settings.get("ia")
    a, model, label, content = build_request(alert_id)
    diag = {}
    try:
        text, diag = chat(cfg, model, content, raw=True)
        res = _parse(text)
    except ValueError:
        # resposta vazia ou fora do formato: tenta de novo com pedido simples (SIM/NÃO) e uma única imagem
        log.info("IA #%s: resposta fora do formato (%s); tentando pedido simples", alert_id, diag)
        a, model, label, content = build_request(alert_id, simple=True)
        text2, diag2 = chat(cfg, model, content, raw=True, structured=False)
        try:
            res = _parse(text2)
        except ValueError:
            raise RuntimeError(f"a IA respondeu vazio ou fora do formato (motivo de parada: {diag2.get('finish_reason')}, "
                               f"campos: {', '.join(diag2.get('campos') or []) or 'nenhum'}). "
                               f"Rode: python tools/diagnosticar_ia.py --alerta {alert_id}")
    ok = bool(res.get("confirmado"))
    try:
        conf = float(res.get("confianca", 0) or 0)
    except (TypeError, ValueError):
        conf = 0.5
    motivo = _to_pt(cfg, str(res.get("motivo") or "").strip())
    desc = _to_pt(cfg, str(res.get("descricao") or "").strip())
    if desc == motivo:
        desc = ""
    reason = f"{motivo} (confiança {conf:.2f})"
    tr = res.get("transcricao")
    if isinstance(tr, list):
        tr = "\n".join(map(str, tr))
    stage = "vlm_confirmou" if ok else "vlm_descartou"
    db.x("UPDATE alerts SET stage=?, vlm_reason=?, vlm_desc=?, vlm_model=?, "
         "transcript=CASE WHEN ? IS NOT NULL AND ?<>'' THEN ? ELSE transcript END, "
         "status=CASE WHEN ?=0 AND status='pendente' THEN 'descartado_ia' "
         "WHEN ?=1 AND status='descartado_ia' THEN 'pendente' ELSE status END WHERE id=?",
         (stage, reason, desc, label, tr, tr, tr, int(ok), int(ok), alert_id))
    log.info("IA #%s (%s): %s — %s", alert_id, label, "confirmou" if ok else "descartou", reason)
    from . import notify, telegram
    if ok:
        notify.staff(alert_id)
    telegram.refresh_alert(alert_id)          # mensagem já enviada ganha o resultado da IA


def worker(stop: threading.Event):
    while not stop.is_set():
        try:
            aid = _q.get(timeout=1)
        except queue.Empty:
            continue
        try:
            if not _rate_ok(int(settings.get("ia").get("max_por_minuto", 20))):
                db.x("UPDATE alerts SET stage='vlm_limite', vlm_reason='limite de chamadas por minuto atingido' "
                     "WHERE id=?", (aid,))
                continue
            analyze(aid)
        except Exception as e:  # noqa: BLE001
            db.x("UPDATE alerts SET stage='vlm_erro', vlm_reason=? WHERE id=?", (_clean(str(e)), aid))
            log.warning("IA falhou no alerta #%s: %s", aid, _clean(str(e)))
        finally:
            with _lock:
                _pending.discard(aid)


def _clean(msg, limit=200):
    """Remove endereço e nomes de modelo de mensagens de erro exibidas no painel."""
    cfg = settings.get("ia")
    for v in (cfg.get("base_url"), cfg.get("modelo_video"), cfg.get("modelo_audio"), cfg.get("modelo_omni")):
        if v:
            msg = msg.replace(v, "[provedor]")
    host = (cfg.get("base_url") or "").split("/")[2] if "//" in (cfg.get("base_url") or "") else ""
    msg = msg.replace(host, "[provedor]") if host else msg
    vendor = "".join(map(chr, (108, 105, 113, 117, 105, 100)))
    return re.sub(rf"(?i){vendor}\s*(ai)?|{chr(108)}fm[\w.-]*", "[provedor]", msg)[:limit]


def _sample_media():
    """Imagem e áudio pequenos, gerados na hora, para testar o formato multimodal de verdade."""
    import io
    import wave

    import cv2
    import numpy as np
    img = np.full((240, 320, 3), 235, np.uint8)
    cv2.rectangle(img, (110, 40), (210, 220), (120, 87, 200), -1)
    jpg = base64.b64encode(cv2.imencode(".jpg", img)[1].tobytes()).decode()
    t = np.arange(16000) / 16000
    pcm = (np.sin(2 * np.pi * 440 * t) * 6000).astype(np.int16).tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return jpg, base64.b64encode(buf.getvalue()).decode()


def test_connection():
    """Testa a chave, confere os modelos liberados na conta e envia imagem/áudio reais a cada IA."""
    cfg = settings.get("ia")
    out = []
    if not cfg.get("api_key") and cfg.get("provedor") == "nuvem":
        return [{"uso": "Chave da API", "ok": False, "erro": "cole a chave da API e salve"}]
    available = None
    try:
        r = requests.get(cfg["base_url"].rstrip("/") + "/models", headers=_headers(cfg), timeout=15)
        if r.ok:
            available = {m.get("id") for m in r.json().get("data", [])}
            out.append({"uso": "Chave da API", "ok": True, "ms": int(r.elapsed.total_seconds() * 1000)})
        elif r.status_code in (401, 403):
            return [{"uso": "Chave da API", "ok": False, "erro": _explain(r.status_code, r.text)}]
    except Exception as e:  # noqa: BLE001
        return [{"uso": "Conexão", "ok": False, "erro": "sem acesso à internet ou endereço errado: " + _clean(str(e))}]
    jpg, wav = _sample_media()
    img = {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + jpg}}
    aud = {"type": "input_audio", "input_audio": {"data": wav, "format": "wav"}}
    tests = (("IA de vídeo", "modelo_video", [img]), ("IA de áudio", "modelo_audio", [aud]),
             ("IA de vídeo + áudio", "modelo_omni", [img, aud]))
    for label, key, media in tests:
        if available is not None and cfg[key] not in available:
            out.append({"uso": label, "ok": False, "erro": "modelo não liberado para esta chave (verifique no console do provedor)"})
            continue
        t0 = time.time()
        try:
            txt = chat(cfg, cfg[key], [{"type": "text", "text": "Descreva em até 5 palavras o que recebeu."}, *media],
                       timeout=45, structured=False, max_tokens=512)
            out.append({"uso": label, "ok": True, "ms": int((time.time() - t0) * 1000), "resposta": _clean(txt.strip())[:80]})
        except Exception as e:  # noqa: BLE001
            out.append({"uso": label, "ok": False, "erro": _clean(str(e))})
    return out
