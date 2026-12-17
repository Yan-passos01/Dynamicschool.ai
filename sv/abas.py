"""Encerra o sistema quando a última aba do painel é fechada.

Cada aba manda um sinal a cada 5 s e avisa quando é fechada. Ao recarregar a página, a aba nova chega em menos de
1 s, então só encerra depois de alguns segundos sem nenhuma aba. Aba em segundo plano manda sinais mais espaçados
(o Chrome reduz os timers dela), por isso tem mais tolerância.
"""
import logging
import threading
import time

log = logging.getLogger("abas")
ATIVO = False          # ligado pelo run.py (desligado com --manter-ligado)
ESPERA_S = 8           # tolerância depois de fechar (recarregar a página não derruba o sistema)
VISIVEL_S = 60         # aba visível sem sinal por mais que isso: considerada fechada
OCULTA_S = 600         # aba em segundo plano: o Chrome espaça os sinais
_abas = {}             # id -> (último sinal, oculta)
_lock = threading.Lock()
_ultimo_fim = 0.0
_ja_abriu = False
_fechadas = {}         # id -> quando fechou (ignora o último sinal que o Chrome manda ao fechar)


def ping(aba_id, oculta=False):
    global _ja_abriu
    if not aba_id:
        return
    k = str(aba_id)[:64]
    with _lock:
        if time.time() - _fechadas.get(k, 0) < 5:
            return
        _abas[k] = (time.time(), bool(oculta))
        _ja_abriu = True


def fechar(aba_id):
    global _ultimo_fim
    k = str(aba_id)[:64]
    with _lock:
        _fechadas[k] = time.time()
        if _abas.pop(k, None) is not None:
            _ultimo_fim = time.time()


def vigiar(stop, encerrar):
    global _ultimo_fim
    while not stop.wait(2):
        if not ATIVO:
            continue
        agora = time.time()
        with _lock:
            for k, (t, oc) in list(_abas.items()):
                if agora - t > (OCULTA_S if oc else VISIVEL_S):
                    _abas.pop(k)
                    _ultimo_fim = agora
            vazio = _ja_abriu and not _abas and agora - _ultimo_fim >= ESPERA_S
        if vazio:
            log.info("A aba do painel foi fechada: encerrando o sistema.")
            encerrar()
            return
