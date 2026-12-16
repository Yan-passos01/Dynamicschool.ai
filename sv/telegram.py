"""Telegram: bot para avisos às famílias e à equipe.

Vínculo seguro: cada aluno tem um código próprio. O responsável abre o link
https://t.me/<bot>?start=<código> e o bot guarda o chat dele (até 2 responsáveis por aluno).
A equipe usa o link com o código da equipe. "/sair" cancela o recebimento.
O bot funciona por consulta (long polling): não precisa de IP público nem de webhook.
"""
import logging
import secrets
import threading
import time

import requests

from . import db, settings

log = logging.getLogger("telegram")
STATUS = {"bot": "", "estado": "desligado", "erro": ""}


def _base():
    cfg = settings.get("telegram")
    return f"{cfg.get('api_base', 'https://api.telegram.org').rstrip('/')}/bot{cfg.get('token', '')}"


def get_me():
    r = requests.get(_base() + "/getMe", timeout=10)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(data.get("description", f"HTTP {r.status_code}"))
    return data["result"]


def _raw_send(chat_id, text):
    r = requests.post(_base() + "/sendMessage", json={"chat_id": chat_id, "text": text}, timeout=10)
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not data.get("ok"):
        raise RuntimeError(data.get("description", f"HTTP {r.status_code}"))
    return str(data["result"]["message_id"])


def send(chat_id, text, access_id=None, tipo="familia"):
    """Retorna (status, detalhe). status: enviada | falhou | simulado"""
    cfg = settings.get("telegram")
    dest = f"tg:{chat_id}"
    if not cfg.get("habilitado") or not cfg.get("token"):
        db.x("INSERT INTO messages (ts,destino,corpo,status,detalhe,access_id,tipo,canal) VALUES (?,?,?,?,?,?,?,?)",
             (time.time(), dest, text, "simulado", "Telegram desligado", access_id, tipo, "telegram"))
        return "simulado", "Telegram desligado (nada foi enviado)"
    err = ""
    for attempt in range(3):
        try:
            mid = _raw_send(chat_id, text)
            db.x("INSERT INTO messages (ts,destino,corpo,status,wamid,detalhe,access_id,tipo,canal) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (time.time(), dest, text, "enviada", mid, "", access_id, tipo, "telegram"))
            return "enviada", "Telegram"
        except Exception as e:  # noqa: BLE001
            err = str(e)[:200]
            if "blocked" in err.lower() or "not found" in err.lower():
                break
            time.sleep(1.5 * (attempt + 1))
    db.x("INSERT INTO messages (ts,destino,corpo,status,detalhe,access_id,tipo,canal) VALUES (?,?,?,?,?,?,?,?)",
         (time.time(), dest, text, "falhou", err, access_id, tipo, "telegram"))
    log.warning("Telegram falhou para %s: %s", chat_id, err)
    return "falhou", err


def new_code():
    return secrets.token_urlsafe(6).replace("-", "x").replace("_", "y")


def team_code():
    cfg = settings.get("telegram")
    if not cfg.get("codigo_equipe"):
        settings.put("telegram", {"codigo_equipe": "EQ" + new_code()})
    return settings.get("telegram")["codigo_equipe"]


def link(code):
    bot = settings.get("telegram").get("bot_username") or STATUS.get("bot")
    return f"https://t.me/{bot}?start={code}" if bot and code else ""


def _reply(chat_id, text):
    try:
        _raw_send(chat_id, text)
    except Exception as e:  # noqa: BLE001
        log.warning("resposta do bot falhou: %s", e)


def _handle(msg):
    chat = msg.get("chat", {})
    chat_id = str(chat.get("id", ""))
    text = (msg.get("text") or "").strip()
    if not chat_id or not text:
        return
    escola = settings.get("geral").get("escola", "a escola")
    if text.lower() in ("/sair", "/stop", "sair"):
        n = 0
        for col in ("tg_chat1", "tg_chat2"):
            n += len(db.q(f"SELECT user_id FROM students WHERE {col}=?", (chat_id,)))
            db.x(f"UPDATE students SET {col}=NULL WHERE {col}=?", (chat_id,))
        eq = [c for c in settings.get("telegram").get("equipe_chat_ids", []) if str(c) != chat_id]
        settings.put("telegram", {"equipe_chat_ids": eq})
        db.audit("telegram_saiu", chat_id)
        _reply(chat_id, "Pronto, você não receberá mais avisos." if n or eq else "Você não estava cadastrado.")
        return
    if not text.startswith("/start"):
        _reply(chat_id, f"Este é o canal de avisos de {escola}. Use o link enviado pela escola para se cadastrar. "
                        f"Para cancelar, envie /sair.")
        return
    code = text.split(" ", 1)[1].strip() if " " in text else ""
    if not code:
        _reply(chat_id, "Use o link de cadastro enviado pela escola.")
        return
    if code == settings.get("telegram").get("codigo_equipe"):
        eq = list(settings.get("telegram").get("equipe_chat_ids", []))
        if chat_id not in map(str, eq):
            eq.append(chat_id)
            settings.put("telegram", {"equipe_chat_ids": eq})
        db.audit("telegram_equipe", chat_id)
        _reply(chat_id, f"Cadastro da equipe concluído. Você receberá os alertas de {escola}.")
        return
    st = db.q("SELECT * FROM students WHERE vinculo=?", (code,), one=True)
    if not st:
        _reply(chat_id, "Código inválido ou já substituído. Peça um novo link à secretaria.")
        return
    first = (st["nome"] or "").split(" ")[0]
    if chat_id in (str(st.get("tg_chat1") or ""), str(st.get("tg_chat2") or "")):
        _reply(chat_id, f"Você já recebe os avisos de {first}.")
        return
    if not st.get("tg_chat1"):
        db.x("UPDATE students SET tg_chat1=? WHERE user_id=?", (chat_id, st["user_id"]))
    elif not st.get("tg_chat2"):
        db.x("UPDATE students SET tg_chat2=? WHERE user_id=?", (chat_id, st["user_id"]))
    else:
        _reply(chat_id, "Este aluno já tem 2 responsáveis cadastrados no Telegram. Fale com a secretaria.")
        return
    db.audit("telegram_vinculo", f"aluno {st['user_id']}")
    _reply(chat_id, f"Pronto! Você vai receber os avisos de entrada e saída de {first} em {escola}. "
                    f"Para cancelar, envie /sair.")


def bot_loop(stop: threading.Event):
    offset = None
    token_seen = None
    while not stop.is_set():
        cfg = settings.get("telegram")
        if not cfg.get("habilitado") or not cfg.get("token"):
            STATUS.update(estado="desligado", erro="")
            stop.wait(3)
            continue
        try:
            if token_seen != cfg["token"]:
                me = get_me()
                STATUS["bot"] = me.get("username", "")
                if me.get("username") and me["username"] != cfg.get("bot_username"):
                    settings.put("telegram", {"bot_username": me["username"]})
                team_code()
                token_seen, offset = cfg["token"], None
            r = requests.get(_base() + "/getUpdates", params={"timeout": 20, "offset": offset,
                                                              "allowed_updates": '["message","callback_query"]'}, timeout=30)
            data = r.json()
            if not data.get("ok"):
                raise RuntimeError(data.get("description", "erro"))
            STATUS.update(estado="online", erro="")
            for up in data.get("result", []):
                offset = up["update_id"] + 1
                if up.get("message"):
                    _handle(up["message"])
                elif up.get("callback_query"):
                    _handle_callback(up["callback_query"])
        except Exception as e:  # noqa: BLE001
            STATUS.update(estado="erro", erro=str(e)[:200])
            token_seen = None
            stop.wait(5)


# ---------------------------------------------------------------------------
# Alertas para a equipe: vídeo da ocorrência + causa + botões de decisão
# ---------------------------------------------------------------------------
import html as _html  # noqa: E402
import json as _json  # noqa: E402

DECISOES = {"confirmado": "Confirmado", "descartado": "Falso alerta", "encaminhado": "Encaminhado à coordenação"}
SEV_TXT = {"critica": "Crítica", "alta": "Alta", "media": "Média", "baixa": "Baixa", "tecnica": "Técnica"}
_alert_lock = threading.Lock()


def causa(a):
    """Frase curta com o motivo do alerta (o mesmo que o painel mostra)."""
    try:
        d = _json.loads(a["detail"] or "{}")
    except Exception:  # noqa: BLE001
        d = {}
    t = a["type"]
    f = {
        "objeto_perigoso": lambda: f"Detector viu {', '.join(d.get('objetos') or ['objeto'])}"
                                   + (f" ({int(float(d['confianca']) * 100)}%)" if d.get("confianca") else "")
                                   + (", na mão de uma pessoa" if d.get("na_mao") else "") + ".",
        "briga": lambda: "Duas pessoas próximas com movimento brusco.",
        "perseguicao": lambda: "Duas pessoas correndo na mesma direção, uma atrás da outra.",
        "queda": lambda: "Pessoa passou de em pé para deitada.",
        "cerco": lambda: f"{d.get('vizinhos', 'Várias')} pessoas ao redor de uma por vários segundos.",
        "fumo": lambda: (f"{d['objeto']} na mão ou na boca." if d.get("objeto")
                         else f"Mão parada na boca {d.get('repeticoes', 3)} vezes, como tragadas."),
        "celular": lambda: f"{d.get('pessoas_com_celular', 1)} pessoa(s) com celular na mão.",
        "aglomeracao": lambda: f"{d.get('pessoas')} pessoas na área (limite {d.get('limite')}).",
        "zona_restrita": lambda: f"Pessoa na área restrita \"{d.get('zona', '')}\".",
        "saida_desacompanhada": lambda: f"Pessoa sozinha na zona de saída \"{d.get('zona', '')}\".",
        "fora_horario": lambda: "Pessoa na imagem com a escola fechada.",
        "som_alto": lambda: "Pico de som bem acima do normal da sala.",
        "gritaria": lambda: "Gritaria prolongada acima do normal da sala.",
        "palavra_chave": lambda: f"Ouvido: \"{d.get('palavra', '')}\".",
        "ameaca_verbal": lambda: f"Possível ameaça verbal ({d.get('gatilho', 'tom elevado')}).",
    }.get(t)
    try:
        return f() if f else a["title"]
    except Exception:  # noqa: BLE001
        return a["title"]


def _caption(a):
    hora = time.strftime("%d/%m às %H:%M:%S", time.localtime(a["ts"]))
    e = _html.escape
    linhas = [f"<b>{e(a['title'])}</b>", f"{e(a['camera_name'])}, {hora}", f"Gravidade: {SEV_TXT.get(a['severity'], a['severity'])}",
              "", f"<b>Causa:</b> {e(causa(a))}"]
    if a["stage"] in ("vlm_confirmou", "vlm_descartou") and (a["vlm_desc"] or a["vlm_reason"]):
        verd = "confirmou" if a["stage"] == "vlm_confirmou" else "não confirmou"
        linhas.append(f"<b>IA {verd}:</b> {e((a['vlm_desc'] or a['vlm_reason'] or '')[:400])}")
    elif a["stage"] == "vlm_analisando":
        linhas.append("<i>IA analisando...</i>")
    if a["status"] in DECISOES:
        quem = (a["decision_note"] or "").strip()
        quando = time.strftime("%H:%M", time.localtime(a["decision_ts"] or time.time()))
        linhas += ["", f"<b>Decisão: {DECISOES[a['status']]}</b>{' por ' + e(quem) if quem else ''} às {quando}"]
    return "\n".join(linhas)[:1020]


def _keyboard(a):
    if a["status"] in DECISOES:
        return {"inline_keyboard": []}
    i = a["id"]
    return {"inline_keyboard": [[{"text": "Confirmar", "callback_data": f"d:{i}:confirmado"},
                                 {"text": "Falso alerta", "callback_data": f"d:{i}:descartado"}],
                                [{"text": "Encaminhar à coordenação", "callback_data": f"d:{i}:encaminhado"}]]}


def _post(method, data=None, files=None, timeout=60):
    if files:
        r = requests.post(_base() + "/" + method, data=data, files=files, timeout=timeout)
    else:
        r = requests.post(_base() + "/" + method, json=data, timeout=timeout)
    out = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not out.get("ok"):
        raise RuntimeError(out.get("description", f"HTTP {r.status_code}"))
    return out.get("result")


def _alert(aid):
    return db.q("SELECT * FROM alerts WHERE id=?", (aid,), one=True)


def send_alert(aid, chats):
    """Em segundo plano: espera o vídeo do evento ficar pronto e envia vídeo + causa + botões."""
    threading.Thread(target=_send_alert, args=(aid, [str(c) for c in chats]), daemon=True, name=f"tg-alerta-{aid}").start()


def _send_alert(aid, chats):
    from .alerts import evid_dir
    g = settings.get("geral")
    limite = time.time() + float(g.get("video_pre_s", 8)) + float(g.get("video_pos_s", 6)) + 40
    a = _alert(aid)
    while a and a["video_status"] not in ("pronto", "erro", "sem_quadros") and time.time() < limite:
        time.sleep(1)
        a = _alert(aid)
    if not a:
        return
    cap, kb = _caption(a), _json.dumps(_keyboard(a))
    video = evid_dir() / a["video_clip"] if a["video_clip"] else None
    fotos = _json.loads(a["evidence"] or "[]")
    foto = evid_dir() / fotos[len(fotos) // 2] if fotos else None
    for chat in chats:
        kind, mid, err = None, None, ""
        try:
            if video and video.exists():
                with open(video, "rb") as fh:
                    res = _post("sendVideo", {"chat_id": chat, "caption": cap, "parse_mode": "HTML", "reply_markup": kb,
                                              "supports_streaming": "true"}, {"video": (video.name, fh, "video/mp4")}, timeout=120)
                kind = "video"
            elif foto and foto.exists():
                with open(foto, "rb") as fh:
                    res = _post("sendPhoto", {"chat_id": chat, "caption": cap, "parse_mode": "HTML", "reply_markup": kb},
                                {"photo": (foto.name, fh, "image/jpeg")})
                kind = "photo"
            else:
                res = _post("sendMessage", {"chat_id": chat, "text": cap, "parse_mode": "HTML", "reply_markup": _keyboard(a)})
                kind = "text"
            mid = str(res["message_id"])
            st = "enviada"
        except Exception as e:  # noqa: BLE001
            st, err = "falhou", str(e)[:200]
            log.warning("Telegram: alerta #%s não foi para %s: %s", aid, chat, err)
        db.x("INSERT INTO messages (ts,destino,corpo,status,wamid,detalhe,access_id,tipo,canal) VALUES (?,?,?,?,?,?,?,?,?)",
             (time.time(), f"tg:{chat}", f"[alerta #{aid}] {a['title']}", st, mid, kind or err, aid, "alerta_equipe", "telegram"))


def refresh_alert(aid):
    """Atualiza a mensagem já enviada (resultado da IA, decisão tomada) e tira os botões depois da decisão."""
    threading.Thread(target=_refresh_alert, args=(aid,), daemon=True).start()


def _refresh_alert(aid):
    a = _alert(aid)
    if not a:
        return
    cap, kb = _caption(a), _keyboard(a)
    for m in db.q("SELECT destino, wamid, detalhe FROM messages WHERE tipo='alerta_equipe' AND access_id=? "
                  "AND status='enviada' AND wamid IS NOT NULL", (aid,)):
        chat = m["destino"].replace("tg:", "")
        try:
            if m["detalhe"] == "text":
                _post("editMessageText", {"chat_id": chat, "message_id": int(m["wamid"]), "text": cap,
                                          "parse_mode": "HTML", "reply_markup": kb})
            else:
                _post("editMessageCaption", {"chat_id": chat, "message_id": int(m["wamid"]), "caption": cap,
                                             "parse_mode": "HTML", "reply_markup": kb})
        except Exception as e:  # noqa: BLE001
            if "not modified" not in str(e):
                log.warning("Telegram: não atualizou o alerta #%s em %s: %s", aid, chat, e)


def _handle_callback(cb):
    """Botões Confirmar / Falso alerta / Encaminhar. Só a equipe cadastrada pode decidir."""
    chat_id = str((cb.get("message") or {}).get("chat", {}).get("id", ""))
    user = cb.get("from") or {}
    nome = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or user.get("username") or "equipe"
    data = cb.get("data") or ""
    resp = "Ação inválida."
    try:
        _, aid, dec = data.split(":")
        aid = int(aid)
        equipe = [str(c) for c in settings.get("telegram").get("equipe_chat_ids") or []]
        if chat_id not in equipe:
            resp = "Este chat não faz parte da equipe."
        elif dec in DECISOES:
            with _alert_lock:
                db.x("UPDATE alerts SET status=?, decision_ts=?, decision_note=? WHERE id=?",
                     (dec, time.time(), f"{nome} (Telegram)", aid))
            db.audit("decisao_alerta", f"#{aid} -> {dec} via Telegram por {nome}")
            resp = f"Registrado: {DECISOES[dec]}"
            _refresh_alert(aid)
    except Exception as e:  # noqa: BLE001
        log.warning("Telegram: botão com erro (%s): %s", data, e)
    try:
        _post("answerCallbackQuery", {"callback_query_id": cb["id"], "text": resp})
    except Exception:  # noqa: BLE001
        pass
