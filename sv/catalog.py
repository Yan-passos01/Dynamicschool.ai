"""Catálogo de analíticos: o que existe, de onde vem o sinal, parâmetros da heurística e modo padrão da IA.

Etapa 1 = heurística (sempre). Etapa 2 = VLM/LLM, por analítico e por câmera:
  off     só heurística
  auto    a heurística dispara e a IA analisa em seguida, automaticamente
  manual  a heurística dispara; a IA só roda quando alguém clica em "Analisar com IA"
"""

HORARIOS = {"k": "horarios", "nome": "Ativo nos horários (vazio = sempre)", "tipo": "text", "padrao": "",
            "ajuda": "Ex.: 07:00-12:30, 13:00-18:00"}

ANALYTICS = [
    # ---------------- Segurança física (vídeo, pose) ----------------
    {"id": "briga", "nome": "Briga / agressão física", "grupo": "Segurança física", "fonte": "video",
     "modelo": "pose", "sev": "media", "vlm_padrao": "auto", "cooldown": 30,
     "descricao": "Duas pessoas próximas com movimento brusco de braços ou corpo.",
     "params": [{"k": "dist_rel", "nome": "Distância máxima (alturas de corpo)", "tipo": "float", "padrao": 0.9},
                {"k": "vel_rel", "nome": "Velocidade mínima de braços (alturas/s)", "tipo": "float", "padrao": 2.2},
                {"k": "duracao_s", "nome": "Duração mínima (s)", "tipo": "float", "padrao": 0.8}, HORARIOS]},
    {"id": "cerco", "nome": "Cerco de uma pessoa por um grupo", "grupo": "Segurança física", "fonte": "video",
     "modelo": "pose", "sev": "media", "vlm_padrao": "auto", "cooldown": 60,
     "descricao": "Várias pessoas ao redor de uma, por alguns segundos.",
     "params": [{"k": "raio_rel", "nome": "Raio (alturas de corpo)", "tipo": "float", "padrao": 1.2},
                {"k": "min_vizinhos", "nome": "Mínimo de pessoas ao redor", "tipo": "int", "padrao": 3},
                {"k": "duracao_s", "nome": "Duração mínima (s)", "tipo": "float", "padrao": 5}, HORARIOS]},
    {"id": "perseguicao", "nome": "Perseguição física", "grupo": "Segurança física", "fonte": "video",
     "modelo": "pose", "sev": "media", "vlm_padrao": "auto", "cooldown": 60,
     "descricao": "Duas pessoas correndo na mesma direção, uma logo atrás da outra.",
     "params": [{"k": "vel_rel", "nome": "Velocidade mínima (alturas/s)", "tipo": "float", "padrao": 1.6},
                {"k": "dist_rel", "nome": "Distância máxima entre elas (alturas)", "tipo": "float", "padrao": 2.5},
                {"k": "duracao_s", "nome": "Duração mínima (s)", "tipo": "float", "padrao": 1.5}, HORARIOS]},
    {"id": "queda", "nome": "Queda", "grupo": "Segurança física", "fonte": "video",
     "modelo": "pose", "sev": "media", "vlm_padrao": "auto", "cooldown": 30,
     "descricao": "Tronco na horizontal logo depois de a pessoa estar em pé.",
     "params": [{"k": "angulo_deitado", "nome": "Ângulo do tronco considerado deitado (°)", "tipo": "float", "padrao": 60},
                {"k": "duracao_s", "nome": "Tempo deitado (s)", "tipo": "float", "padrao": 1.0},
                {"k": "em_pe_antes_s", "nome": "Janela em pé antes (s)", "tipo": "float", "padrao": 3.0}, HORARIOS]},
    {"id": "objeto_perigoso", "nome": "Objeto possivelmente perigoso", "grupo": "Segurança física", "fonte": "video",
     "modelo": "objetos", "sev": "alta", "vlm_padrao": "auto", "cooldown": 10,
     "descricao": "Faca, tesoura ou taco visíveis; aceita confiança menor quando o objeto está na mão de alguém. Confirmação humana sempre.",
     "params": [{"k": "conf_min", "nome": "Confiança mínima (objeto solto)", "tipo": "float", "padrao": 0.30},
                {"k": "conf_na_mao", "nome": "Confiança mínima (objeto na mão)", "tipo": "float", "padrao": 0.18},
                {"k": "quadros_min", "nome": "Quadros com detecção para alertar (1 = na hora)", "tipo": "int", "padrao": 1}, HORARIOS]},

    # ---------------- Áreas e horários ----------------
    {"id": "zona_restrita", "nome": "Presença em área restrita", "grupo": "Áreas e horários", "fonte": "video",
     "modelo": "pose", "sev": "alta", "vlm_padrao": "manual", "cooldown": 120, "requer": "zona:restrita",
     "descricao": "Pessoa dentro de uma zona do tipo Restrita, nos horários da zona.",
     "params": []},
    {"id": "fora_horario", "nome": "Presença fora do horário", "grupo": "Áreas e horários", "fonte": "video",
     "modelo": "pose", "sev": "alta", "vlm_padrao": "manual", "cooldown": 300,
     "descricao": "Qualquer pessoa na imagem com a escola fechada (limpeza e manutenção: ajuste os horários).",
     "params": [{"k": "horarios_fechado", "nome": "Horários com a escola fechada", "tipo": "text",
                 "padrao": "19:30-23:59, 00:00-06:00"},
                {"k": "duracao_s", "nome": "Duração mínima (s)", "tipo": "float", "padrao": 10}]},
    {"id": "saida_desacompanhada", "nome": "Pessoa sozinha na saída", "grupo": "Áreas e horários", "fonte": "video",
     "modelo": "pose", "sev": "alta", "vlm_padrao": "manual", "cooldown": 60, "requer": "zona:saida",
     "descricao": "Uma pessoa sozinha numa zona do tipo Saída (portão, CEI). Não infere idade.",
     "params": [{"k": "raio_rel", "nome": "Ninguém num raio de (alturas de corpo)", "tipo": "float", "padrao": 2.5}]},
    {"id": "area_reservada", "nome": "Duas pessoas em área reservada (protocolo)", "grupo": "Áreas e horários",
     "fonte": "video", "modelo": "pose", "sev": "media", "vlm_padrao": "off", "cooldown": 600, "requer": "zona:reservada",
     "descricao": "Exatamente duas pessoas numa zona Reservada por tempo prolongado. Texto neutro, sem acusação.",
     "params": []},
    {"id": "aglomeracao", "nome": "Lotação / aglomeração", "grupo": "Áreas e horários", "fonte": "video",
     "modelo": "pose", "sev": "media", "vlm_padrao": "off", "cooldown": 300,
     "descricao": "Contagem acima do limite (na zona do tipo Contagem, ou na imagem inteira).",
     "params": [{"k": "limite", "nome": "Limite de pessoas", "tipo": "int", "padrao": 30},
                {"k": "duracao_s", "nome": "Duração mínima (s)", "tipo": "float", "padrao": 60}, HORARIOS]},
    {"id": "linha", "nome": "Contagem de passagem (portão)", "grupo": "Áreas e horários", "fonte": "video",
     "modelo": "pose", "sev": "baixa", "vlm_padrao": "off", "cooldown": 0, "requer": "linha", "sem_alerta": True,
     "descricao": "Conta quem cruza a linha e em qual sentido. Confirma a passagem dos terminais faciais.",
     "params": []},

    # ---------------- Convivência (vídeo) ----------------
    {"id": "isolamento", "nome": "Isolamento prolongado", "grupo": "Convivência", "fonte": "video",
     "modelo": "pose", "sev": "baixa", "vlm_padrao": "off", "cooldown": 900,
     "descricao": "Pessoa sozinha e parada por muito tempo. Registro para a coordenação, não indica bullying.",
     "params": [{"k": "raio_rel", "nome": "Ninguém num raio de (alturas de corpo)", "tipo": "float", "padrao": 3.0},
                {"k": "duracao_s", "nome": "Tempo sozinho (s)", "tipo": "float", "padrao": 300}, HORARIOS]},
    {"id": "celular", "nome": "Uso de celular", "grupo": "Convivência", "fonte": "video",
     "modelo": "objetos", "sev": "baixa", "vlm_padrao": "manual", "cooldown": 60,
     "descricao": "Celular na mão por alguns segundos. Indicador agregado por sala, não por aluno.",
     "params": [{"k": "duracao_s", "nome": "Celular visto por (s)", "tipo": "float", "padrao": 3},
                {"k": "min_pessoas", "nome": "Mínimo de pessoas com celular", "tipo": "int", "padrao": 1}, HORARIOS]},

    # ---------------- Áudio ----------------
    {"id": "som_alto", "nome": "Som alto (pico)", "grupo": "Áudio", "fonte": "audio", "modelo": "audio",
     "sev": "media", "vlm_padrao": "manual", "cooldown": 30,
     "descricao": "Pico de barulho: batida, estouro, grito curto, objeto caindo. Dispara na hora.",
     "params": [{"k": "db_acima", "nome": "dB acima do normal da sala", "tipo": "float", "padrao": 18},
                {"k": "min_dbfs", "nome": "Nível mínimo (dBFS)", "tipo": "float", "padrao": -25},
                {"k": "pico_dbfs", "nome": "Pico absoluto que sempre dispara (dBFS)", "tipo": "float", "padrao": -3},
                HORARIOS]},
    {"id": "palavra_chave", "nome": "Palavra-chave falada", "grupo": "Áudio", "fonte": "audio", "modelo": "audio",
     "sev": "media", "vlm_padrao": "manual", "cooldown": 20,
     "descricao": "Escuta contínua com transcrição local: dispara quando alguém fala uma palavra ou frase da lista. "
                  "Requer a transcrição ligada em Inteligência artificial.",
     "params": [{"k": "palavras", "nome": "Palavras/frases desta câmera (separe por vírgula)", "tipo": "text",
                 "padrao": "socorro, me ajuda, para com isso, larga ele", "ajuda": "Ex.: socorro, me solta, polícia"},
                {"k": "usar_lista_geral", "nome": "Usar também a lista geral (1 = sim, 0 = não)", "tipo": "int",
                 "padrao": 1}, HORARIOS]},
    {"id": "gritaria", "nome": "Gritaria prolongada", "grupo": "Áudio", "fonte": "audio", "modelo": "audio",
     "sev": "media", "vlm_padrao": "manual", "cooldown": 90,
     "descricao": "Nível sonoro muito acima do normal da própria sala.",
     "params": [{"k": "db_acima", "nome": "dB acima da linha de base", "tipo": "float", "padrao": 14},
                {"k": "min_dbfs", "nome": "Nível mínimo (dBFS)", "tipo": "float", "padrao": -28},
                {"k": "duracao_s", "nome": "Duração mínima (s)", "tipo": "float", "padrao": 3}, HORARIOS]},
    {"id": "ameaca_verbal", "nome": "Agressão verbal / ameaça", "grupo": "Áudio", "fonte": "audio",
     "modelo": "audio", "sev": "media", "vlm_padrao": "auto", "cooldown": 120,
     "descricao": "Etapa 1: fala em tom elevado (ou palavra-gatilho na transcrição local). "
                  "Etapa 2: a IA de áudio ouve o trecho e avalia ameaça, insulto ou humilhação.",
     "params": [{"k": "db_acima", "nome": "Fala elevada: dB acima da base", "tipo": "float", "padrao": 9},
                {"k": "duracao_s", "nome": "Duração mínima (s)", "tipo": "float", "padrao": 1.5}, HORARIOS]},
]

TECH = {
    "camera_offline": ("Câmera sem imagem", "tecnica", "sistema"),
    "camera_congelada": ("Imagem congelada ou obstruída", "tecnica", "sistema"),
    "audio_indisponivel": ("Câmera sem trilha de áudio", "tecnica", "sistema"),
    "catraca_offline": ("Terminal facial sem comunicação", "tecnica", "sistema"),
    "acesso_divergente": ("Divergência na catraca", "alta", "acesso"),
}

TITLES = {  # título do alerta (texto neutro)
    "briga": "Possível agressão física", "cerco": "Possível cerco de uma pessoa por um grupo",
    "perseguicao": "Possível perseguição física", "queda": "Possível queda",
    "objeto_perigoso": "Possível objeto perigoso", "zona_restrita": "Presença em área restrita",
    "fora_horario": "Presença fora do horário", "saida_desacompanhada": "Pessoa sozinha na zona de saída",
    "area_reservada": "Situação fora do protocolo em área reservada", "aglomeracao": "Lotação acima do limite",
    "isolamento": "Pessoa sozinha por tempo prolongado", "fumo": "Possível fumo ou vape",
    "celular": "Uso de celular em sala", "gritaria": "Gritaria prolongada",
    "som_alto": "Som alto detectado", "palavra_chave": "Palavra-chave detectada",
    "ameaca_verbal": "Possível agressão verbal",
}

# Analíticos guardados fora da plataforma (não aparecem no painel e não rodam). Ficam aqui só para
# os alertas antigos continuarem com nome e para poder religar no futuro: basta mover de volta para ANALYTICS.
ARQUIVADOS = [
    {"id": "fumo", "nome": "Vape / cigarro eletrônico", "grupo": "Convivência", "fonte": "video",
     "modelo": "pose", "sev": "media", "vlm_padrao": "auto", "cooldown": 60,
     "descricao": "Vape na mão ou na boca, ou mão fechada parada na boca por 1 s ou mais (tragada). Mão aberta, garrafa, copo, comida, celular ou faca na mão não contam. A IA confirma.",
     "params": [{"k": "vape_segundos", "nome": "Vape visto na mão/boca por (s)", "tipo": "float", "padrao": 1.0},
                {"k": "tempo_na_boca_s", "nome": "Mão fechada na boca por (s), cada vez", "tipo": "float", "padrao": 1.0},
                {"k": "vezes", "nome": "Quantas vezes (só pelo gesto)", "tipo": "int", "padrao": 2},
                {"k": "janela_s", "nome": "Dentro de quantos segundos", "tipo": "float", "padrao": 60},
                {"k": "exigir_mao_fechada", "nome": "Exigir mão fechada (1 = sim, 0 = não)", "tipo": "int", "padrao": 1},
                {"k": "distancia_rel", "nome": "Distância mão-rosto (em larguras de ombro)", "tipo": "float", "padrao": 0.95}, HORARIOS]},
]

BY_ID = {a["id"]: a for a in ANALYTICS + ARQUIVADOS}
ZONE_TYPES = [("restrita", "Restrita"), ("saida", "Saída"), ("reservada", "Reservada"), ("contagem", "Contagem")]


def info(type_):
    """(título, severidade, origem) de qualquer tipo de alerta."""
    if type_ in TECH:
        return TECH[type_]
    a = BY_ID[type_]
    return TITLES.get(type_, a["nome"]), a["sev"], a["fonte"]


def default_config(ids_on=()):
    return {a["id"]: {"on": a["id"] in ids_on, "vlm": a["vlm_padrao"],
                      "params": {p["k"]: p["padrao"] for p in a["params"]}} for a in ANALYTICS}


# todo analítico ganha o ajuste do intervalo mínimo entre um alerta e outro (padrão = o do catálogo)
for _a in ANALYTICS:
    if not any(p["k"] == "intervalo_s" for p in _a["params"]):
        _a["params"].insert(0, {"k": "intervalo_s", "nome": "Intervalo mínimo entre alertas (s)", "tipo": "float",
                                "padrao": _a["cooldown"], "ajuda": "Mínimo 1 s. Menor = alerta mais vezes enquanto a situação continua"})


def cooldown_for(cam, aid):
    try:
        return max(1.0, float(params_for(cam, aid).get("intervalo_s", BY_ID[aid]["cooldown"])))
    except (TypeError, ValueError):
        return BY_ID[aid]["cooldown"]


def params_for(cam, aid):
    a = BY_ID[aid]
    base = {p["k"]: p["padrao"] for p in a["params"]}
    base.update(((cam.get("analytics") or {}).get(aid) or {}).get("params") or {})
    return base


def enabled(cam, aid):
    return bool(((cam.get("analytics") or {}).get(aid) or {}).get("on"))


def vlm_mode(cam, aid):
    if aid not in BY_ID:
        return "off"
    return ((cam.get("analytics") or {}).get(aid) or {}).get("vlm", BY_ID[aid]["vlm_padrao"])


def public():
    return {"analytics": ANALYTICS, "zone_types": ZONE_TYPES,
            "tech": {k: {"titulo": v[0], "sev": v[1], "fonte": v[2]} for k, v in TECH.items()}}
