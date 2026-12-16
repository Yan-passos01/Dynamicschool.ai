"""Áudio por câmera (ou microfone do Mac): ffmpeg -> PCM 16 kHz mono -> heurísticas (etapa 1) -> alerta com trecho
WAV para a IA (etapa 2).

Escuta contínua nas câmeras com áudio autorizado:
  som alto        pico de volume (batida, grito curto, estouro)
  gritaria        volume alto prolongado
  agressão verbal fala em tom elevado
  palavra-chave   transcrição local contínua; dispara quando ouve uma palavra/frase da lista
Os últimos ~40 s ficam só na memória. Só a janela de um alerta é gravada.
"""
import json
import logging
import queue
import re
import shutil
import subprocess
import threading
import time
import unicodedata
from collections import deque

import numpy as np

from . import alerts, catalog, config, settings, sources
from .heuristics import in_schedule

log = logging.getLogger("audio")
SR = 16000
CHUNK_S = 0.5
CHUNK_BYTES = int(SR * CHUNK_S) * 2
_asr_model = None
_asr_name = None
_asr_lock = threading.Lock()
ASR_STATUS = {"estado": "desligada", "erro": ""}


def _norm(t):
    t = unicodedata.normalize("NFKD", str(t).lower())
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).split())


def _asr():
    """Carrega o modelo de transcrição uma vez (compartilhado entre câmeras)."""
    global _asr_model, _asr_name
    cfg = settings.get("asr")
    name = cfg.get("modelo", "small")
    with _asr_lock:
        if _asr_model is None or _asr_name != name:
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                ASR_STATUS.update(estado="indisponível", erro="instale: pip install faster-whisper")
                raise
            ASR_STATUS.update(estado="carregando", erro="")
            _asr_model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=int(cfg.get("threads", 4)))
            _asr_name = name
            ASR_STATUS.update(estado="ativa", erro="")
            log.info("transcrição local pronta (modelo %s)", name)
        return _asr_model


# filtro de voz: corta zumbido grave (ar-condicionado, rede elétrica) e chiado agudo, tira ruído de fundo
# constante e nivela a fala (voz baixa e voz alta chegam parecidas). Só para a transcrição.
CLEAN_FILTER = "highpass=f=130,highpass=f=130,lowpass=f=7000,afftdn=nf=-25:tn=1,dynaudnorm=f=150:g=15:p=0.9:m=20"


def clean_audio(audio):
    """audio float32 16 kHz -> mesmo áudio limpo (ffmpeg). Se falhar, devolve o original."""
    if audio is None or len(audio) < SR // 4 or not shutil.which("ffmpeg"):
        return audio
    try:
        out = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                              "-af", CLEAN_FILTER, "-f", "f32le", "-ar", str(SR), "-ac", "1", "-"],
                             input=np.asarray(audio, np.float32).tobytes(), capture_output=True, timeout=20)
        y = np.frombuffer(out.stdout, np.float32)
        return y if out.returncode == 0 and len(y) > len(audio) * 0.9 else audio
    except Exception:  # noqa: BLE001
        return audio


# frases que o Whisper "inventa" em silêncio/ruído (vêm de legendas de vídeo do treino)
HALLUCINATIONS = ("legendas pela comunidade", "amara.org", "obrigado por assistir", "obrigada por assistir", "inscreva-se",
                  "se inscreva", "deixe seu like", "ative o sininho", "legenda", "transcricao", "tradução", "e aí pessoal",
                  "até a próxima", "musica", "♪", "palavras importantes")


def transcribe(audio, hint_words=(), clean=None):
    """Transcreve com as opções que mais acertam em sala de aula. Retorna (texto, confiança 0-1)."""
    cfg = settings.get("asr")
    clean = cfg.get("limpar_audio", True) if clean is None else clean
    if clean:
        audio = clean_audio(audio)
    hint = ", ".join(list(hint_words)[:30])
    kw = dict(language="pt", task="transcribe", beam_size=int(cfg.get("beam", 5)), best_of=5,
              temperature=[0.0, 0.2, 0.4], condition_on_previous_text=False,
              no_speech_threshold=0.6, log_prob_threshold=-1.0, compression_ratio_threshold=2.4,
              vad_filter=True, vad_parameters={"min_silence_duration_ms": 400, "speech_pad_ms": 300, "threshold": 0.35},
              initial_prompt=("Conversa de alunos numa sala de aula no Brasil. " + (f"Podem aparecer: {hint}." if hint else "")))
    model = _asr()
    try:
        segments, _ = model.transcribe(audio, hotwords=hint or None, **kw)
        segments = list(segments)
    except TypeError:                                   # versão antiga do faster-whisper sem hotwords
        segments, _ = model.transcribe(audio, **kw)
        segments = list(segments)
    parts, probs = [], []
    for sg in segments:
        t = sg.text.strip()
        nt = _norm(t)
        if not t or (sg.no_speech_prob > 0.6 and sg.avg_logprob < -0.8) or sg.avg_logprob < -1.2:
            continue
        if any(h in nt for h in HALLUCINATIONS) and len(nt) < 60:
            continue
        parts.append(t)
        probs.append(float(np.exp(sg.avg_logprob)))
    return " ".join(parts).strip(), (round(sum(probs) / len(probs), 2) if probs else 0.0)


def keywords_for(cam):
    """Palavras-chave da câmera + lista geral (Inteligência artificial › Transcrição)."""
    own = str(catalog.params_for(cam, "palavra_chave").get("palavras", "") or "")
    words = [w.strip() for w in re.split(r"[,;\n]", own) if w.strip()]
    if catalog.params_for(cam, "palavra_chave").get("usar_lista_geral", True):
        words += settings.get("asr").get("gatilhos", []) or []
    seen, out = set(), []
    for w in words:
        n = _norm(w)
        if n and n not in seen:
            seen.add(n)
            out.append((w, n))
    return out


OPTIONAL_WORDS = {"a", "o", "as", "os", "de", "da", "do", "e", "um", "uma"}


def find_keyword(text, kws, tolerance=None):
    """Acha a frase exata; com tolerância, aceita a frase ouvida com pequenos erros ("vo te pega" = "vou te pegar").
    Retorna (frase, 'exata'|'parecida') ou None."""
    nt = " " + re.sub(r"[^\w\s]", " ", _norm(text)) + " "
    for orig, n in kws:
        if re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", nt):
            return orig, "exata"
    if tolerance is None:
        tolerance = float(settings.get("asr").get("tolerancia", 0.82))
    if tolerance >= 1:
        return None
    from difflib import SequenceMatcher
    toks = nt.split()
    for orig, n in kws:
        k = n.split()
        if len(k) == 1 and len(n) < 6:                 # palavra curta solta: só exata (evita falso alarme)
            continue
        for size in {max(1, len(k) - 1), len(k), len(k) + 1}:
            for i in range(0, max(0, len(toks) - size) + 1):
                ctoks = toks[i:i + size]
                cand = " ".join(ctoks)
                if not cand or SequenceMatcher(None, cand, n).ratio() < tolerance:
                    continue
                # cada palavra da frase precisa aparecer (parecida); só artigos podem faltar ("cala boca")
                need = [w for w in k if w not in OPTIONAL_WORDS]
                if all(any(SequenceMatcher(None, w, c).ratio() >= 0.7 for c in ctoks) for w in need):
                    return orig, "parecida"
    return None


def probe_audio(src):
    p = sources.parse(src)
    if p["kind"] == "webcam":
        return {"codec": "microfone"} if p["mic"] is not None else None
    if not shutil.which("ffprobe"):
        return {"codec": "?"}
    path = str(config.path(p["path"])) if p["kind"] == "file" else src
    cmd = ["ffprobe", "-v", "error"] + (["-rtsp_transport", "tcp", "-timeout", "8000000"] if p["kind"] == "rtsp" else []) + \
          ["-select_streams", "a", "-show_entries", "stream=codec_name,sample_rate", "-of", "json", path]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        streams = json.loads(out.stdout or "{}").get("streams", [])
        if out.returncode == 0 and not streams:
            return None
        return {"codec": streams[0].get("codec_name"), "sample_rate": streams[0].get("sample_rate")} if streams else {"codec": "?"}
    except Exception:  # noqa: BLE001
        return {"codec": "?"}


class AudioWorker(threading.Thread):
    def __init__(self, cam, vw):
        super().__init__(daemon=True, name=f"aud-{cam['id']}")
        self.cam, self.vw = cam, vw
        self.id, self.name = cam["id"], cam["nome"]
        self.ring = deque(maxlen=int(40 / CHUNK_S))
        self.levels = deque(maxlen=60)
        self.context = deque()
        self.asr_q: "queue.Queue" = queue.Queue(maxsize=20)
        self.kws = keywords_for(cam)
        vw.audio = self

    def _set(self, s):
        self.vw.status["audio"] = s

    def clip(self, seconds=None):
        s = float(seconds or settings.get("ia").get("segundos_audio", 15))
        chunks = list(self.ring)[-int(s / CHUNK_S):]
        return b"".join(chunks) if chunks else None

    def _fire(self, aid, detail):
        if not catalog.enabled(self.cam, aid):
            return
        if not in_schedule(catalog.params_for(self.cam, aid).get("horarios", "")):
            return
        detail = dict(detail, niveis=list(self.levels)[-40:])
        alerts.raise_alert(self.id, self.name, aid, detail, list(self.vw.buffer), self._context_text(),
                           audio=self.clip(), cooldown=catalog.cooldown_for(self.cam, aid),
                           vlm_mode=catalog.vlm_mode(self.cam, aid), worker=self.vw)

    def _listening(self):
        return bool(settings.get("asr").get("habilitada")) and (
            catalog.enabled(self.cam, "palavra_chave") or catalog.enabled(self.cam, "ameaca_verbal"))

    def run(self):
        if not shutil.which("ffmpeg"):
            self._set("ffmpeg ausente")
            log.error("ffmpeg não encontrado: brew install ffmpeg")
            return
        src = self.vw.src
        info = probe_audio(src)
        if info is None:
            self._set("sem trilha no stream" if sources.parse(src)["kind"] != "webcam" else "sem microfone")
            if sources.parse(src)["kind"] != "webcam":
                alerts.raise_alert(self.id, self.name, "audio_indisponivel",
                                   {"dica": "Ative 'Vídeo e Áudio' no perfil do stream (câmera ou NVR)."}, cooldown=3600)
            return
        log.info("[%s] áudio: %s", self.name, info)
        threading.Thread(target=self._asr_loop, daemon=True).start()
        inp = sources.ffmpeg_audio_input(src, config.path)
        while not self.vw.stopped():
            cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", *inp, "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self._set("ativo")
            try:
                self._loop(proc)
            finally:
                proc.kill()
                err = proc.stderr.read().decode(errors="ignore")[-300:] if proc.stderr else ""
                if err.strip():
                    log.warning("[%s] áudio: %s", self.name, err.strip().splitlines()[-1])
                    if "permission" in err.lower() or "not authorized" in err.lower():
                        self._set("sem permissão do microfone")
            if not self.vw.stopped():
                if self.vw.status.get("audio") != "sem permissão do microfone":
                    self._set("reconectando")
                self.vw.stop.wait(3)
        self._set("parado")

    def _loop(self, proc):
        base = deque(maxlen=240)
        loud_since = speech_since = None
        seg, silent, prev = [], 0, None
        while not self.vw.stopped():
            raw = proc.stdout.read(CHUNK_BYTES)
            if not raw or len(raw) < CHUNK_BYTES:
                return
            self.ring.append(raw)
            pcm = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
            db = float(20 * np.log10(np.sqrt(np.mean(pcm ** 2)) + 1e-9))
            peak = float(20 * np.log10(np.max(np.abs(pcm)) + 1e-9))
            b = float(np.median(base)) if len(base) > 20 else -50.0
            base.append(db)
            now = time.time()
            self.levels.append(round(db, 1))
            self.vw.status["audio_db"] = round(db, 1)

            # som alto: pico (batida, grito curto, estouro)
            sa = catalog.params_for(self.cam, "som_alto")
            if (db > b + sa["db_acima"] and db > sa["min_dbfs"]) or peak > sa["pico_dbfs"]:
                self._fire("som_alto", {"dbfs": round(db, 1), "pico_dbfs": round(peak, 1), "base_dbfs": round(b, 1)})

            # gritaria: volume alto prolongado
            g = catalog.params_for(self.cam, "gritaria")
            if db > b + g["db_acima"] and db > g["min_dbfs"]:
                loud_since = loud_since or now
                if now - loud_since >= g["duracao_s"]:
                    self._fire("gritaria", {"dbfs": round(db, 1), "base_dbfs": round(b, 1),
                                            "duracao_s": round(now - loud_since, 1)})
                    loud_since = None
            else:
                loud_since = None

            # agressão verbal (etapa 1 pelo tom de voz)
            v = catalog.params_for(self.cam, "ameaca_verbal")
            if b + v["db_acima"] < db <= b + g["db_acima"]:
                speech_since = speech_since or now
                if now - speech_since >= v["duracao_s"]:
                    self._fire("ameaca_verbal", {"gatilho": "fala em tom elevado", "dbfs": round(db, 1),
                                                 "base_dbfs": round(b, 1)})
                    speech_since = None
            else:
                speech_since = None

            # escuta contínua: recorta trechos de fala para a transcrição local
            if self._listening():
                if db > max(b + 4, -55):
                    if not seg and prev is not None:
                        seg.append(prev)                 # meio segundo antes: não corta o começo da frase
                    seg.append(pcm)
                    silent = 0
                elif seg:
                    silent += 1
                    seg.append(pcm)
                # fecha o trecho em pausa de 1,5 s ou aos 12 s (frase inteira dá contexto ao modelo)
                if seg and (silent >= 3 or len(seg) * CHUNK_S >= 12):
                    if len(seg) - silent >= 2:
                        try:
                            self.asr_q.put_nowait((now, np.concatenate(seg)))
                        except queue.Full:
                            self.vw.status["transcricao"] = "atrasada (fila cheia): use modelo menor"
                    seg, silent = [], 0
            elif seg:
                seg, silent = [], 0
            prev = pcm

    def _asr_loop(self):
        last_text = ""
        while not self.vw.stopped():
            try:
                t, audio = self.asr_q.get(timeout=1)
            except queue.Empty:
                continue
            t0 = time.time()
            try:
                text, conf = transcribe(audio, [o for o, _ in self.kws])
            except ImportError:
                self.vw.status["transcricao"] = "indisponível: pip install faster-whisper"
                time.sleep(30)
                continue
            except Exception as e:  # noqa: BLE001
                log.warning("[%s] transcrição falhou: %s", self.name, e)
                continue
            self.vw.status["asr_ms"] = int((time.time() - t0) * 1000)
            if not text or _norm(text) == _norm(last_text):
                continue
            self.vw.status["transcricao"] = "ativa"
            self.vw.status["ultima_fala"] = time.strftime("%H:%M:%S", time.localtime(t)) + ", " + text[-160:]
            self.vw.status["asr_confianca"] = conf
            # procura a frase também emendando com o trecho anterior (frase cortada entre dois trechos)
            recent = [s_ for t_, s_ in self.context if t_ > t - 15][-1:]
            joined = " ".join(recent + [text])
            self.context.append((t, text))
            last_text = text
            while self.context and self.context[0][0] < time.time() - 60:
                self.context.popleft()
            hit = find_keyword(joined, self.kws)
            if hit:
                word, how = hit
                det = {"palavra": word, "frase": joined[-220:], "reconhecimento": how, "confianca_transcricao": conf}
                if catalog.enabled(self.cam, "palavra_chave"):
                    self._fire("palavra_chave", det)
                else:
                    self._fire("ameaca_verbal", {"gatilho": word, "reconhecimento": how})

    def _context_text(self):
        return "\n".join(time.strftime("%H:%M:%S", time.localtime(t)) + "  " + s for t, s in self.context) or None
