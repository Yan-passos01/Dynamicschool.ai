"""Configurações editáveis pelo painel (guardadas no banco). Segredos nunca voltam inteiros para o navegador."""
import base64
import copy
import hashlib
import hmac
import json
import secrets
import time

from . import db

# Endpoint e modelos do provedor de IA em nuvem (padrão). O painel nunca os exibe: mostra "padrão".
_d = lambda s: base64.b64decode(s).decode()  # noqa: E731
_IA_URL = _d("aHR0cHM6Ly9hcGkubGlxdWlkLmFpL29wZW5haS92MQ==")
_IA_MODELS = {"modelo_video": _d("bGZtMy12bC0yYg=="), "modelo_audio": _d("bGZtMy1hdWRpby0yYg=="), "modelo_omni": _d("bGZtMy1vbW5pLTJi")}

DEFAULTS = {
    "geral": {"escola": "Escola Piloto", "marca": "dynamicschool.ai", "modo_sombra": True, "retencao_horas": 72,
              "salvar_video": True, "video_pre_s": 8, "video_pos_s": 6, "video_fps": 10, "video_largura": 640},
    "ia": {
        "habilitada": False,
        "provedor": "nuvem",                        # nuvem (padrão) | local (servidor compatível com OpenAI)
        "base_url": _IA_URL,
        "api_key": "",
        **_IA_MODELS,
        "usar_omni_na_fusao": True,
        "mosaico": True,
        "saida_estruturada": True,                  # pede JSON garantido pelo schema (o modelo não "pensa em voz alta")                            # junta os quadros numa imagem só (mais estável em modelos pequenos)
        "quadros": 6,
        "segundos_audio": 15,
        "timeout_s": 60,
        "max_por_minuto": 20,
    },
    "asr": {"habilitada": True, "modelo": "small", "limpar_audio": True, "beam": 5, "tolerancia": 0.82, "threads": 4, "gatilhos": [
        "vou te pegar", "vou te matar", "vou te bater", "te quebro", "te arrebento", "cala a boca",
        "ninguém gosta de você", "vai apanhar"]},
    "mensageria": {"familias": "whatsapp", "equipe": "whatsapp", "equipe_quando": "na_hora", "avisar_entrada": True, "avisar_saida": True,
                   "severidade_minima_equipe": "media"},
    "whatsapp": {"modo": "dry_run", "token": "", "phone_number_id": "", "api_version": "v21.0",
                 "template_entrada": "aviso_entrada", "template_saida": "aviso_saida",
                 "template_equipe": "alerta_equipe", "idioma": "pt_BR", "verify_token": "mvpepic", "equipe": []},
    "telegram": {"habilitado": False, "token": "", "bot_username": "", "codigo_equipe": "", "equipe_chat_ids": [],
                 "api_base": "https://api.telegram.org"},
    "acesso": {"janela_camera_s": 6, "exigir_camera": True, "dedup_minutos": 10},
    "motor": {"modelo_pose": "yolo26n-pose.pt", "modelo_objetos": "yolo26n.pt", "device": "auto", "lote": 10,
              "detector_objetos": "rfdetr", "rfdetr_tamanho": "small", "rfdetr_pesos": "", "rfdetr_classes": "",
              "objetos_nas_maos": True, "conf_objetos": 0.3,
              "detector_vape": "yoloe", "vape_palavras": "vape, electronic cigarette, vape pen, e-cigarette, pod vape, disposable vape",
              "vape_conf": 0.25, "maos_fechadas": True,
              "conf": 0.4, "imgsz": 640, "largura_analise": 960, "offline_s": 15, "congelada_s": 30},
}
SECRET_KEYS = {"api_key", "token"}
_cache: dict = {}


def get(section) -> dict:
    if section in _cache:
        return _cache[section]
    row = db.q("SELECT value FROM settings WHERE key=?", (section,), one=True)
    val = copy.deepcopy(DEFAULTS.get(section, {}))
    if row:
        val.update(json.loads(row["value"]))
    if section == "geral" and val.get("marca") in (None, "", "MVP EPIC"):
        val["marca"] = "dynamicschool.ai"
    if section == "ia":
        if val.get("provedor") not in ("nuvem", "local"):
            val["provedor"] = "nuvem"
        for k, v in [("base_url", _IA_URL), *_IA_MODELS.items()]:
            if not val.get(k):
                val[k] = v
    _cache[section] = val
    return val


def put(section, data: dict):
    cur = get(section).copy()
    for k, v in data.items():
        if k in SECRET_KEYS and isinstance(v, str) and v.startswith("••••"):
            continue                       # valor mascarado: mantém o atual
        cur[k] = v
    if section == "ia":                    # vazio = padrão do provedor em nuvem
        for k, v in [("base_url", _IA_URL), *_IA_MODELS.items()]:
            if not str(cur.get(k) or "").strip():
                cur[k] = v
    db.x("INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)", (section, json.dumps(cur, ensure_ascii=False)))
    _cache.pop(section, None)
    db.audit("configuracao", f"{section} alterado")
    return cur


def masked(section):
    out = dict(get(section))
    for k in SECRET_KEYS:
        if out.get(k):
            out[k] = "••••" + str(out[k])[-4:]
    if section == "ia":                    # nunca expõe endpoint e modelos padrão no painel
        if out.get("base_url") == _IA_URL:
            out["base_url"] = ""
        for k, v in _IA_MODELS.items():
            if out.get(k) == v:
                out[k] = ""
    if section == "telegram":
        out.pop("api_base", None)
    return out


# ---------------- autenticação do painel ----------------
def _hash(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()


def auth():
    row = db.q("SELECT value FROM settings WHERE key='auth'", one=True)
    return json.loads(row["value"]) if row else {}


def _save_auth(a):
    db.x("INSERT OR REPLACE INTO settings (key,value) VALUES ('auth',?)", (json.dumps(a),))


def init_auth(initial_password, initial_ia_password):
    a = auth()
    if not a.get("secret"):
        salt = secrets.token_hex(8)
        a = {"secret": secrets.token_hex(32), "salt": salt, "hash": _hash(initial_password, salt), "padrao": True}
    if not a.get("ia_hash"):
        a["ia_salt"] = secrets.token_hex(8)
        a["ia_hash"] = _hash(initial_ia_password, a["ia_salt"])
        a["ia_padrao"] = True
    _save_auth(a)
    return a


def check_password(pw):
    a = auth()
    return bool(a) and secrets.compare_digest(_hash(pw, a["salt"]), a["hash"])


def set_password(pw):
    a = auth()
    a["salt"] = secrets.token_hex(8)
    a["hash"] = _hash(pw, a["salt"])
    a["padrao"] = False
    _save_auth(a)
    db.audit("senha", "senha do painel alterada")


# ---------------- senha da área de Inteligência artificial ----------------
IA_UNLOCK_S = 30 * 60


def check_ia_password(pw):
    a = auth()
    return bool(a.get("ia_hash")) and secrets.compare_digest(_hash(pw, a["ia_salt"]), a["ia_hash"])


def set_ia_password(pw):
    a = auth()
    a["ia_salt"] = secrets.token_hex(8)
    a["ia_hash"] = _hash(pw, a["ia_salt"])
    a["ia_padrao"] = False
    _save_auth(a)
    db.audit("senha_ia", "senha da área de IA alterada")


def ia_token():
    a = auth()
    exp = int(time.time()) + IA_UNLOCK_S
    sig = hmac.new(a["secret"].encode(), f"ia|{a['ia_hash']}|{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def ia_token_ok(tok):
    try:
        exp, sig = tok.split(".", 1)
        if int(exp) < time.time():
            return False
        a = auth()
        good = hmac.new(a["secret"].encode(), f"ia|{a['ia_hash']}|{exp}".encode(), hashlib.sha256).hexdigest()
        return secrets.compare_digest(sig, good)
    except Exception:  # noqa: BLE001
        return False
