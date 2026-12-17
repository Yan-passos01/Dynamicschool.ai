"""Mensageria: escolhe o canal (WhatsApp, Telegram ou ambos) para famílias e equipe."""
import time

from . import db, settings, telegram, whatsapp

SEV_ORDER = {"tecnica": 0, "baixa": 1, "media": 2, "alta": 3, "critica": 4}
OK = ("simulado", "enviada", "entregue", "lida")


def _channels(who):
    c = settings.get("mensageria").get(who, "whatsapp")
    return {"whatsapp": ["whatsapp"], "telegram": ["telegram"], "ambos": ["whatsapp", "telegram"]}.get(c, ["whatsapp"])


def family(st, sentido, ts, access_id):
    """Envia o aviso de entrada/saída a todos os responsáveis nos canais escolhidos. Retorna (status, detalhe)."""
    first = (st["nome"] or "").split(" ")[0]
    hora = time.strftime("%Hh%M", time.localtime(ts))
    wa = settings.get("whatsapp")
    verbo = "saiu da escola" if sentido == "saida" else "chegou à escola"
    tpl = wa.get("template_saida" if sentido == "saida" else "template_entrada")
    text = f"Olá! Informamos que {first} {verbo} às {hora}."
    results = []
    chans = _channels("familias")
    if "whatsapp" in chans:
        for p in [p for p in (st.get("telefone"), st.get("telefone2")) if p]:
            results.append(("WhatsApp",) + whatsapp.send_template(p, tpl, [first, hora], text, access_id))
    if "telegram" in chans:
        for c in [c for c in (st.get("tg_chat1"), st.get("tg_chat2")) if c]:
            results.append(("Telegram",) + telegram.send(c, text, access_id))
    if not results:
        return None, "sem contato no canal escolhido"
    ok = [r for r in results if r[1] in OK]
    status = "enviada" if any(r[1] == "enviada" for r in ok) else (ok[0][1] if ok else "falhou")
    detail = f"{len(ok)} de {len(results)} aviso(s) · " + ", ".join(sorted({r[0] for r in results}))
    if not ok:
        detail = results[0][2]
    return status, detail


def has_contact(st):
    chans = _channels("familias")
    return bool(("whatsapp" in chans and (st.get("telefone") or st.get("telefone2")))
                or ("telegram" in chans and (st.get("tg_chat1") or st.get("tg_chat2"))))


def staff(alert_id):
    """Aviso mínimo à equipe: tipo, local, hora, severidade. Nunca imagem ou nome. Desligado em modo sombra."""
    if settings.get("geral").get("modo_sombra", True):
        return
    m = settings.get("mensageria")
    a = db.q("SELECT * FROM alerts WHERE id=?", (alert_id,), one=True)
    if not a or a["notified"] or a["status"] in ("descartado", "descartado_ia", "confirmado", "encaminhado"):
        return
    if SEV_ORDER.get(a["severity"], 0) < SEV_ORDER.get(m.get("severidade_minima_equipe", "media"), 2):
        return
    db.x("UPDATE alerts SET notified=1 WHERE id=?", (alert_id,))
    hora = time.strftime("%H:%M", time.localtime(a["ts"]))
    sev = {"critica": "CRÍTICA", "alta": "ALTA", "media": "MÉDIA", "baixa": "BAIXA"}.get(a["severity"], a["severity"].upper())
    marca = settings.get("geral").get("marca", "dynamicschool.ai")
    text = f"{marca} · {sev} · {a['camera_name']} · {hora} · {a['title']}. Verifique no painel."
    chans = _channels("equipe")
    if "whatsapp" in chans:
        wa = settings.get("whatsapp")
        for phone in wa.get("equipe") or []:
            whatsapp.send_template(phone, wa.get("template_equipe", "alerta_equipe"),
                                   [sev, a["camera_name"], hora, a["title"]], text, tipo="equipe")
    if "telegram" in chans:
        chats = settings.get("telegram").get("equipe_chat_ids") or []
        if chats and settings.get("telegram").get("habilitado"):
            telegram.send_alert(alert_id, chats)        # vídeo + causa + botões de decisão
