/* dynamicschool.ai — painel */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const hhmm = ts => new Date(ts*1000).toLocaleTimeString("pt-BR",{hour:"2-digit",minute:"2-digit"});
const hms = ts => new Date(ts*1000).toLocaleTimeString("pt-BR");
const dthm = ts => new Date(ts*1000).toLocaleString("pt-BR",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
const clone = o => JSON.parse(JSON.stringify(o));

async function api(url, opts = {}) {
  const o = {...opts, headers: {"Content-Type": "application/json", ...(opts.headers || {})}};
  if (o.body && typeof o.body !== "string") o.body = JSON.stringify(o.body);
  const r = await fetch(url, o);
  if (r.status === 401) { location.href = "/login"; throw new Error("sessão expirada"); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.detail) || `Erro ${r.status}`);
  return data;
}
function toast(msg) {
  const t = document.createElement("div"); t.className = "toast"; t.setAttribute("role","status"); t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), 3200);
}
function openModal(html, cls = "") {
  $("#modal").innerHTML = `<div class="modal" role="dialog" aria-modal="true"><div class="box ${cls}">${html}</div></div>`;
  const m = $("#modal .modal");
  m.addEventListener("mousedown", e => { if (e.target === m) closeModal(); });
  setTimeout(() => { const f = $("#modal input, #modal select"); f && f.focus(); }, 30);
  return $("#modal .box");
}
function closeModal(){ $("#modal").innerHTML = ""; }
document.addEventListener("keydown", e => { if (e.key === "Escape" && $("#modal").innerHTML) closeModal(); });

/* ---------- textos ---------- */
const SEV = {critica:"Crítica",alta:"Alta",media:"Média",baixa:"Baixa",tecnica:"Técnica"};
const SRC = {video:"Vídeo",audio:"Áudio","video+audio":"Vídeo + Áudio",acesso:"Catraca + câmera",sistema:"Sistema"};
const STAGE = {heuristica:["Heurística","lil"],vlm_analisando:["IA analisando","blue"],vlm_confirmou:["IA confirmou","bad"],
  vlm_descartou:["IA descartou","off"],vlm_erro:["Erro na IA","warn"],vlm_limite:["Limite da IA atingido","warn"]};
const STATUS = {pendente:"Aguardando revisão",confirmado:"Confirmado",descartado:"Descartado",encaminhado:"Encaminhado",descartado_ia:"Descartado pela IA"};
const VLM = {off:"Desligada",auto:"Automática",manual:"Manual"};
const CANAL = {whatsapp:"WhatsApp", telegram:"Telegram", ambos:"WhatsApp + Telegram"};
const SENT = v => v === "saida" ? "saída" : "entrada";
const vs = v => v==="online"||v==="ativo" ? "ok" : (v==="offline"||String(v).startsWith("erro")||v==="sem trilha no stream"||v==="ffmpeg ausente" ? "bad"
  : (String(v).startsWith("desligado")||v==="desativada"||v==="desativado"||v==="parada"||v==="parado" ? "off" : "warn"));
const kpi = (l,v,h) => `<div class="kpi"><div class="l">${l}</div><div class="kv">${v}</div><div class="h">${h}</div></div>`;

let K = {}, CAT = null, page = "", selA = null, selE = null, selImg = 0, timer = null;

// "Ver detalhes" que continua aberto quando a página se atualiza sozinha
const OPEN = new Set();
document.addEventListener("toggle", e => { const d = e.target; if (d.matches && d.matches("details[data-k]")) d.open ? OPEN.add(d.dataset.k) : OPEN.delete(d.dataset.k); }, true);
const mais = (k, conteudo, rotulo = "Ver detalhes") => `<details class="mais" data-k="${esc(k)}" ${OPEN.has(k) ? "open" : ""}><summary>${rotulo}</summary><div class="mais-c">${conteudo}</div></details>`;
const dot = c => `<span class="dot ${c}" aria-hidden="true"></span>`;
const ehArquivo = src => !!src && !/^webcam:/.test(src) && !/:\/\//.test(src) && /\.(mp4|mov|m4v|avi|mkv|webm|jpe?g|png|bmp|webp)$/i.test(src);
const stLabel = v => ({online:"Online", offline:"Sem imagem", reconectando:"Reconectando", parada:"Parada", parado:"Parado", desativada:"Desativada", ativo:"Ativo"}[v] || (/^erro/.test(v||"") ? "Erro" : (v||"")));
const PIX = "data:image/gif;base64,R0lGODlhAQABAAAAACwAAAAAAQABAAA=";

function statusPop() {
  const ms = (K.mensageria||{}).familias, simul = K.whatsapp_modo!=="cloud" && ms!=="telegram";
  const aviso = K.senha_padrao || K.modo_sombra;
  return `<details class="pop" data-k="pop-status"><summary>${dot(aviso ? "warn" : "ok")}${aviso ? "Atenção" : "Sistema ok"}</summary><div class="popbox">
    ${K.modo_sombra ? `<p class="popwarn">Modo sombra ligado: nenhum alerta é enviado à equipe. <a href="#mensageria">Desligar</a></p>` : ""}
    ${K.senha_padrao ? `<p class="popwarn">A senha do painel ainda é a inicial. <a href="#geral">Trocar senha</a></p>` : ""}
    <div class="poprow"><span>Avisos à equipe</span><b>${K.modo_sombra ? "Modo sombra (não envia)" : "Ativos"}</b></div>
    <div class="poprow"><span>Análise com IA</span><b>${K.ia ? "Ligada" : "Desligada"}</b></div>
    <div class="poprow"><span>Aviso às famílias</span><b>${CANAL[ms] || "WhatsApp"}${simul ? " (simulado)" : ""}</b></div>
    <div class="poprow"><span>Câmeras online</span><b>${K.cams_online} de ${K.cams_total}</b></div>
    <div class="poprow"><span>Terminais online</span><b>${K.terminais_online} de ${K.terminais}</b></div></div></details>`;
}
function chips() {
  return (K.modo_sombra ? '<span class="chip fill">Modo sombra</span>' : '<span class="chip red">Avisos à equipe ativos</span>')
    + `<span class="chip">IA ${K.ia ? "ligada" : "desligada"}</span>`
    + `<span class="chip">Famílias: ${CANAL[(K.mensageria||{}).familias] || "WhatsApp"}${K.whatsapp_modo!=="cloud" && (K.mensageria||{}).familias!=="telegram" ? " (WhatsApp simulado)" : ""}</span>`;
}
const header = (t, sub, actions = "") => `<header class="head"><div><h1>${t}</h1>${sub ? `<p>${sub}</p>` : ""}</div><div class="chips">${actions}${statusPop()}${temaBtn()}</div></header>`;

/* ---------- modo escuro ---------- */
const lerTema = () => { try { return localStorage.getItem("epic_tema") || "claro"; } catch (e) { return "claro"; } };
let TEMA = lerTema();
document.documentElement.dataset.tema = TEMA;
function temaBtn() {
  const escuro = TEMA === "escuro";
  return `<button class="iconbtn" id="btnTema" title="${escuro ? "Modo claro" : "Modo escuro"}" aria-label="${escuro ? "Ativar modo claro" : "Ativar modo escuro"}">${escuro
    ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/></svg>'
    : '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/></svg>'}</button>`;
}
document.addEventListener("click", e => {
  if (!e.target.closest("#btnTema")) return;
  TEMA = TEMA === "escuro" ? "claro" : "escuro";
  document.documentElement.dataset.tema = TEMA;
  try { localStorage.setItem("epic_tema", TEMA); } catch (er) { /* sem armazenamento: vale só nesta aba */ }
  $$("#btnTema").forEach(b => b.outerHTML = temaBtn());
});

/* ---------- aviso de nova ocorrência (canto superior direito, com som) ---------- */
let ultimoAlerta = null, audioCtx = null;
const desbloquearSom = () => { try { audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)(); if (audioCtx.state === "suspended") audioCtx.resume(); } catch (e) { /* sem som */ } };
document.addEventListener("pointerdown", desbloquearSom, {once: true});
document.addEventListener("keydown", desbloquearSom, {once: true});
function tocarSom(sev) {
  try {
    desbloquearSom(); if (!audioCtx) return;
    const t0 = audioCtx.currentTime, notas = sev === "critica" ? [880, 660, 880, 660] : [740, 988];
    notas.forEach((f, i) => { const o = audioCtx.createOscillator(), g = audioCtx.createGain();
      o.type = "sine"; o.frequency.value = f; o.connect(g); g.connect(audioCtx.destination);
      const t = t0 + i * 0.16; g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.25, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.14);
      o.start(t); o.stop(t + 0.15); });
  } catch (e) { /* sem som */ }
}
function avisar(a) {
  let box = $("#avisos");
  if (!box) { box = document.createElement("div"); box.id = "avisos"; box.setAttribute("aria-live", "assertive"); document.body.appendChild(box); }
  const n = document.createElement("div");
  n.className = `aviso sev-${a.severity}`;
  n.innerHTML = `<div class="aviso-t"><b>${esc(a.title)}</b><button class="aviso-x" aria-label="Fechar">×</button></div>
    <div class="m12">${esc(a.camera_name)}, ${hhmm(a.ts)}</div><button class="btn sm pri aviso-ver">Ver ocorrência</button>`;
  n.querySelector(".aviso-x").onclick = () => n.remove();
  n.querySelector(".aviso-ver").onclick = () => { selA = a.id; n.remove(); if (location.hash === "#alertas" && PAGES.alertas.render) PAGES.alertas.refresh(); else location.hash = "#alertas"; };
  box.prepend(n);
  while (box.children.length > 4) box.lastChild.remove();
  setTimeout(() => n.remove(), 15000);
  tocarSom(a.severity);
}
async function vigiarAlertas() {
  try {
    const novos = await api("/api/alerts?limit=15");
    const maxId = novos.reduce((m, a) => Math.max(m, a.id), 0);
    if (ultimoAlerta !== null) novos.filter(a => a.id > ultimoAlerta && a.severity !== "tecnica").reverse().forEach(avisar);
    ultimoAlerta = Math.max(ultimoAlerta ?? 0, maxId);
  } catch (e) { /* sem conexão: tenta de novo */ }
}
setInterval(vigiarAlertas, 3000);
vigiarAlertas();

/* ================= roteamento ================= */
const PAGES = {};
async function go() {
  const p = location.hash.slice(1) || "alertas";
  page = PAGES[p] ? p : "alertas";
  $$("#menu a").forEach(a => { const on = a.dataset.p === page || (page === "ia" && a.dataset.p === "geral"); a.classList.toggle("on", on); on ? a.setAttribute("aria-current","page") : a.removeAttribute("aria-current"); });
  clearInterval(timer);
  await loadKpis();
  $("#main").innerHTML = `<div class="page" id="pg"></div>`;
  try { await PAGES[page].mount($("#pg")); } catch (e) { $("#pg").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  if (PAGES[page].refresh) timer = setInterval(async () => { await loadKpis(); PAGES[page].refresh(); }, 2500);
}
window.addEventListener("hashchange", go);
$("#sair").onclick = async () => { await api("/api/logout", {method:"POST"}); location.href = "/login"; };

async function loadKpis() {
  try {
    if (!CAT) CAT = await api("/api/catalog");
    K = await api("/api/kpis");
    const m = K.motor || {};
    $("#rodape").innerHTML = `${K.cams_online}/${K.cams_total} câmeras, ${K.terminais_online}/${K.terminais} terminais<br>Análise: ${m.quadros_s||0} quadros/s (${esc(m.device)})`;
    marca();
    const bA = $("#bAlert"); bA.textContent = K.pendentes; bA.classList.toggle("hide", !K.pendentes);
    const bB = $("#bAcc"); bB.textContent = K.acessos_acao; bB.classList.toggle("hide", !K.acessos_acao);
  } catch (e) { console.warn(e); }
}
let logoV;
function marca() {
  const img = $("#logoEscola"), pad = $("#logoPadrao");
  $("#nomeEscola").textContent = K.escola || "dynamicschool.ai";
  if (K.logo_v === logoV) return;
  logoV = K.logo_v;
  if (K.logo_v) { img.src = `/api/logo?v=${K.logo_v}`; img.hidden = false; pad.style.display = "none"; }
  else { img.hidden = true; img.removeAttribute("src"); pad.style.display = ""; }
}
const anName = id => (CAT.analytics.find(a => a.id === id) || {}).nome || (CAT.tech[id] || {}).titulo || id;

/* ================= PAINEL DE ALERTAS ================= */
let ALERTS = [], CAMS = [], FONTES = [];
PAGES.alertas = {
  async mount(el) {
    el.innerHTML = header("Alertas", "")
      + `<div class="kpis" id="kA"></div>
      <section aria-labelledby="fontes-t" class="fontes-box">
        <div class="fchips" id="fontes" role="group" aria-label="Fontes ativas"></div>
        <div id="fontesMais"></div>
      </section>
      <div class="row">
        <section class="card col1" aria-labelledby="fila-t">
          <h2 id="fila-t">Ocorrências</h2>
          <div class="filtros">
          <select id="ffonte" aria-label="Fonte"><option value="">Todas as fontes</option></select>
          <select id="fstat" aria-label="Situação"><option value="ocorrencias">Todas as ocorrências</option><option value="ativos">Sem os descartados</option><option value="pendente">Aguardando revisão</option><option value="ia">Confirmados pela IA</option>
          <option value="descartado_ia">Descartados pela IA</option><option value="tecnica">Avisos técnicos</option><option value="todos">Tudo, com técnicos</option></select></div>
          <div class="lst livro" id="alist"></div>
        </section>
        <section class="card col2" id="adet" aria-live="polite"></section>
      </div>`;
    $("#fstat").onchange = () => this.render();
    $("#ffonte").onchange = () => { this.renderFontes(); this.render(); };
    $(".fontes-box").onclick = e => { const b = e.target.closest("[data-fonte]"); if (!b) return;
      $("#ffonte").value = $("#ffonte").value === b.dataset.fonte ? "" : b.dataset.fonte; this.renderFontes(); this.render(); };
    await this.refresh();
  },
  renderFontes() {
    const sel = $("#ffonte").value;
    const vid = st => ({online:["ok","Online"], offline:["bad","Sem imagem"], reconectando:["warn","Reconectando"], parada:["off","Parada"]}[st] || [/erro/.test(st||"") ? "bad" : (st==="online"?"ok":"off"), /erro/.test(st||"") ? "Sem comunicação" : (st||"Parada")]);
    $("#fontes").innerHTML = FONTES.length ? FONTES.map(f => { const [cls] = vid(f.video), n = f.terminal ? f.acessos_hoje : f.alertas_hoje;
      return `<button class="fchip ${sel===f.id?"on":""}" data-fonte="${esc(f.id)}" title="${f.terminal ? "Passagens hoje" : "Ocorrências hoje"}">${dot(cls)}<span>${esc(f.nome)}</span>${n ? `<b>${n}</b>` : ""}</button>`; }).join("")
      : '<span class="muted">Nenhuma fonte ligada. Cadastre em Câmeras.</span>';
    const card = f => { const [cls, txt] = vid(f.video);
      if (f.terminal) return `<div class="fonte"><div class="sp"><b>${esc(f.nome)}</b><span class="pill ${cls}">${esc(txt)}</span></div><span class="m12">${esc(f.tipo)}</span>
        <span class="fl">${f.acessos_hoje} passagem(ns) hoje${f.ultimo_acesso ? `, última às ${hhmm(f.ultimo_acesso)}` : ""}</span>${/erro/.test(f.video||"") ? `<span class="fl muted">${esc(f.video.replace(/^erro:\s*/,""))}</span>` : ""}</div>`;
      return `<div class="fonte"><div class="sp"><b>${esc(f.nome)}</b><span class="pill ${cls}">${esc(txt)}</span></div>
        <span class="m12">${esc(f.tipo)}${f.pessoas!=null && f.video==="online" ? `, ${f.pessoas} pessoa(s) agora` : ""}</span>
        <span class="fl">${f.alertas_hoje} ocorrência(s) hoje${f.pendentes ? `, ${f.pendentes} aguardando` : ""}${f.ultimo ? `. Última: ${esc(f.ultimo.title)} às ${hhmm(f.ultimo.ts)}` : ""}</span>
        <span class="fl muted">${f.analiticos.length ? `Analíticos ligados: ${esc(f.analiticos.join(", "))}` : "Nenhum analítico ligado: esta fonte não gera alertas"}</span>
        ${f.ultima_fala ? `<span class="fl muted">Última fala: ${esc(f.ultima_fala)}</span>` : ""}</div>`; };
    $("#fontesMais").innerHTML = FONTES.length ? mais("fontes", `<div class="fontes">${FONTES.map(card).join("")}</div>`, "Ver detalhes das fontes") : "";
    const ff = $("#ffonte"), cur = ff.value;
    ff.innerHTML = '<option value="">Todas as fontes</option>' + FONTES.map(f => `<option value="${esc(f.id)}">${esc(f.nome)}</option>`).join("");
    ff.value = cur;
  },
  async refresh() {
    [ALERTS, CAMS, FONTES] = await Promise.all([api("/api/alerts?limit=600"), api("/api/cameras"), api("/api/fontes")]);
    this.renderFontes();
    $("#kA").innerHTML = kpi("Aguardando revisão", K.pendentes, "") + kpi("Ocorrências hoje", K.alertas_hoje, "")
      + kpi("Câmeras online", `${K.cams_online} de ${K.cams_total}`, "");
    this.render();
  },
  filtered() {
    const f = $("#fstat").value, fo = $("#ffonte").value;
    return ALERTS.filter(a => !fo || a.camera_id === fo).filter(a => f==="todos" || (f==="ocorrencias" && a.severity!=="tecnica")
      || (f==="ativos" && a.severity!=="tecnica" && !["descartado","descartado_ia"].includes(a.status))
      || (f==="pendente" && a.status==="pendente") || (f==="ia" && a.stage==="vlm_confirmou")
      || (f==="descartado_ia" && a.status==="descartado_ia") || (f==="tecnica" && a.severity==="tecnica"));
  },
  render() {
    const L = this.filtered();
    if ((selA === null || !ALERTS.some(a => a.id === selA)) && L.length) selA = L[0].id;
    $("#alist").innerHTML = L.length ? L.map(a => { const st = STAGE[a.stage] || [a.stage,"off"];
      return `<button class="item reg sev-${a.severity} ${a.status==="pendente"?"pend":""} ${a.id===selA?"sel":""}" data-id="${a.id}">
        <span class="sp"><span class="t15 tit">${esc(a.title)}</span><span class="hora">${hhmm(a.ts)}</span></span>
        <span class="sp m12"><span>${esc(a.camera_name)}</span><span class="stt">${a.status==="pendente" ? "" : (STATUS[a.status]||esc(a.status))}</span></span></button>`; }).join("")
      : `<p class="muted">${$("#ffonte").value ? "Esta fonte não tem ocorrências neste filtro. Veja ao lado quais analíticos estão ligados nela." : "Nenhum alerta neste filtro."}</p>`;
    $$("#alist .item").forEach(b => b.onclick = () => { selA = +b.dataset.id; selImg = 0; this.render(); });
    this.detail();
  },
  detail() {
    const a = ALERTS.find(x => x.id === selA), box = $("#adet");
    if (!a) { box.innerHTML = '<p class="muted">Nenhum alerta selecionado.</p>'; this.sig = ""; return; }
    // não redesenha (e não interrompe o vídeo/áudio tocando) se nada mudou no alerta
    const sig = JSON.stringify([a.id, a.stage, a.status, a.video_status, a.video_clip, a.vlm_desc, a.transcript, a.decision_ts, a.severity, a.title, selImg, K.modo_sombra]);
    if (sig === this.sig && box.innerHTML) return;
    this.sig = sig;
    const cam = CAMS.find(c => c.id === a.camera_id) || {}, d = a.detail || {}, st = STAGE[a.stage] || [a.stage,"off"];
    const ev = a.evidence || []; if (selImg >= ev.length) selImg = 0;
    const sinais = describe(a);
    const vurl = a.video_clip ? `/api/evidence/${encodeURIComponent(a.video_clip)}` : "";
    const player = vurl
      ? `<div class="vid"><video controls preload="metadata" playsinline src="${vurl}" ${ev.length ? `poster="/api/evidence/${encodeURIComponent(ev[0])}"` : ""} style="width:100%;height:100%;background:#1C2036"></video></div>
         <div class="sp"><span class="m12">${esc(K.video_pre_s ?? 8)} s antes e ${esc(K.video_pos_s ?? 6)} s depois do evento${cam.audio ? ", com áudio" : ""}</span><a class="lnk" href="${vurl}" download="alerta_${a.id}.mp4">Baixar vídeo</a></div>`
      : `<div class="vid">${ev.length ? `<img src="/api/evidence/${encodeURIComponent(ev[selImg])}" alt="Quadro ${selImg+1} do alerta">`
          : `<div class="empty">${a.severity==="tecnica" ? "Sem imagem neste alerta técnico" : "Sem quadros salvos"}</div>`}
          <span class="cap">${esc(a.camera_id)}, ${hms(a.ts)}</span>
          ${a.video_status==="gravando" ? `<span class="cap" style="top:auto;bottom:8px;background:#B42318;padding:2px 8px;border-radius:6px">● Gravando o vídeo do evento…</span>` : ""}</div>
         ${a.video_status==="erro" ? `<p class="err" style="margin:0">Não foi possível gravar o vídeo deste evento (veja o log).</p>` : ""}`;
    const thumbs = ev.length > 1 ? `<div><h3>Quadros enviados à IA</h3><div class="thumbs">${ev.map((n,i)=>`<button class="${i===selImg&&!vurl?"on":""}" data-i="${i}" aria-label="Quadro ${i+1}"><img src="/api/evidence/${encodeURIComponent(n)}" alt=""></button>`).join("")}</div></div>` : "";
    const niveis = d.niveis || Object.keys(d).filter(k=>k.startsWith("fusao_")).map(k=>d[k]&&d[k].niveis).find(Boolean);
    let audio = `<div><h3>Áudio</h3>`;
    if (!cam.audio && a.sources !== "audio" && !a.audio_clip) audio += `<div class="graybox">Áudio desligado neste ambiente (só onde a escola autorizou).</div>`;
    else {
      if (niveis) { const mn = Math.min(...niveis), mx = Math.max(...niveis);
        audio += `<div class="wave" aria-hidden="true">${niveis.map(v=>`<span class="${v>mn+12?"hot":""}" style="height:${6+Math.round(34*(v-mn)/Math.max(mx-mn,1))}px"></span>`).join("")}</div>`; }
      if (a.audio_clip) audio += `<audio controls preload="metadata" src="/api/evidence/${encodeURIComponent(a.audio_clip)}"></audio>`;
      if (a.transcript) audio += `<div style="display:flex;flex-direction:column;gap:4px">${a.transcript.split("\n").filter(Boolean).map(l=>`<p class="ln">${esc(l)}</p>`).join("")}</div>`;
      else if (!niveis && !a.audio_clip) audio += `<div class="graybox">Sem evento de áudio neste intervalo.</div>`;
      else audio += `<p class="muted" style="margin:0;font-size:12px">${a.stage==="vlm_confirmou"||a.stage==="vlm_descartou" ? "Sem falas relevantes na análise da IA." : "A transcrição aparece aqui depois da análise da IA de áudio."}</p>`;
    }
    audio += "</div>";
    const canIA = !["vlm_analisando"].includes(a.stage) && (ev.length || a.audio_clip);
    const iaBox = `<div class="iabox"><div class="sp"><span><span class="pill ${st[1]}">${st[0]}</span> <span class="muted">Modo da IA neste analítico: ${VLM[a.vlm_mode] || "Desligada"}</span></span>
        ${canIA ? `<button class="btn sm" id="btnIA">${["vlm_confirmou","vlm_descartou","vlm_erro","vlm_limite"].includes(a.stage) ? "Reanalisar com IA" : "Analisar com IA"}</button>` : ""}</div>
      ${a.vlm_desc ? `<p style="margin:0;font-size:14px;line-height:1.5">${esc(a.vlm_desc)}</p>` : ""}
      ${a.vlm_reason ? `<p class="muted" style="margin:0">${esc(a.vlm_reason)}${a.vlm_model ? `, ${esc(a.vlm_model)}` : ""}</p>` : ""}</div>`;
    const waTxt = `${K.marca || "dynamicschool.ai"}, ${(SEV[a.severity]||"").toUpperCase()}, ${a.camera_name}, ${hhmm(a.ts)}, ${a.title}. Verifique no painel.`;
    const ia1 = a.vlm_desc ? a.vlm_desc : (a.stage === "vlm_analisando" ? "A IA está analisando." : "");
    box.innerHTML = `
      <div class="dhead"><div style="min-width:0"><h2 class="dtit">${esc(a.title)}</h2>
        <p class="muted" style="margin:4px 0 0">${esc(a.camera_name)}, ${dthm(a.ts)}</p></div>
        <span class="pill ${a.severity}">${SEV[a.severity]||a.severity}</span></div>
      ${player}
      <div class="resumo">${sinais.map(x => `<p>${esc(x)}</p>`).join("")}${ia1 ? `<p><b>IA:</b> ${esc(ia1)}</p>` : ""}</div>
      <div class="btns"><button class="btn pri" data-d="confirmado">Confirmar</button><button class="btn" data-d="descartado">Falso alerta</button><button class="btn" data-d="encaminhado">Encaminhar à coordenação</button>
        <span class="muted dstat">${a.status==="pendente" ? "Aguardando sua decisão" : `${STATUS[a.status]||esc(a.status)}${a.decision_ts ? ` em ${dthm(a.decision_ts)}` : ""}`}</span></div>
      ${mais("alerta-det", `${iaBox}<div class="two">${audio}${thumbs}</div>
        <div class="why"><b>Por que este nível?</b><p>${esc(whyLevel(a, cam))}</p></div>
        ${a.severity!=="tecnica" ? `<div style="display:flex;flex-direction:column;gap:6px"><div class="muted">${K.modo_sombra ? "Modo sombra ligado: nada é enviado à equipe (desligue em Sistema)" : (a.notified ? "Enviado à equipe" : "Ainda não enviado à equipe")}${(K.mensageria||{}).equipe==="whatsapp" ? "" : ". No Telegram vão o vídeo, a causa e os botões de decisão"}</div><div class="wa">${esc(waTxt)}</div></div>` : ""}
        <p class="muted" style="margin:0">Nenhuma punição é automática. Fonte: ${SRC[a.sources]||esc(a.sources)}.</p>
        <details><summary>Dados técnicos</summary><pre>${esc(JSON.stringify(d,null,2))}</pre></details>`)}`;
    $$(".thumbs button", box).forEach(b => b.onclick = () => { if (vurl) { window.open(`/api/evidence/${encodeURIComponent(ev[+b.dataset.i])}`, "_blank"); return; } selImg = +b.dataset.i; this.detail(); });
    $$("[data-d]", box).forEach(b => b.onclick = async () => { await api(`/api/alerts/${a.id}/decision`, {method:"POST", body:{decision:b.dataset.d}}); toast("Decisão registrada."); this.refresh(); });
    const bi = $("#btnIA", box);
    if (bi) bi.onclick = async () => { bi.disabled = true; try { await api(`/api/alerts/${a.id}/ia`, {method:"POST"}); toast("Enviado para a IA."); this.refresh(); } catch (e) { toast(e.message); bi.disabled = false; } };
  }
};

function describe(a) {
  const d = a.detail || {}, out = [];
  const add = (t, o) => { if (!o) return; const m = {
    briga: () => `Duas pessoas próximas com movimento brusco (${o.vel_rel ?? "?"} alturas de corpo por segundo).`,
    perseguicao: () => `Duas pessoas correndo na mesma direção, uma atrás da outra (${o.vel_rel ?? "?"} alturas/s).`,
    queda: () => "Tronco na horizontal logo depois de a pessoa estar em pé.",
    cerco: () => `${o.vizinhos} pessoas ao redor de uma por vários segundos.`,
    isolamento: () => `Pessoa sozinha e parada por cerca de ${o.minutos} min. Registro neutro, não indica bullying.`,
    aglomeracao: () => `${o.pessoas} pessoas na área (limite ${o.limite}).`,
    zona_restrita: () => `${o.pessoas} pessoa(s) na área restrita "${o.zona}".`,
    saida_desacompanhada: () => `Uma pessoa sozinha na zona de saída "${o.zona}".`,
    area_reservada: () => `Duas pessoas na área reservada "${o.zona}" por cerca de ${o.minutos} min. Situação fora do protocolo, sem acusação.`,
    fora_horario: () => `${o.pessoas} pessoa(s) na imagem com a escola fechada.`,
    fumo: () => o.objeto ? `${o.objeto} na mão ou na boca.` : `Mão parada na boca ${o.repeticoes ?? 3} vezes seguidas, como tragadas.`,
    celular: () => `${o.pessoas_com_celular} pessoa(s) com celular nas mãos.`,
    objeto_perigoso: () => `Detector viu: ${(o.objetos||[]).join(", ")}. Confirme imediatamente.`,
    som_alto: () => `Pico de som: ${o.dbfs} dBFS (pico ${o.pico_dbfs}), ${(o.dbfs-o.base_dbfs).toFixed(0)} dB acima do normal.`,
    palavra_chave: () => `Palavra-chave "${o.palavra}" ouvida: "${o.frase}"`,
    gritaria: () => `Nível ${o.dbfs} dBFS, ${(o.dbfs-o.base_dbfs).toFixed(0)} dB acima do normal desta sala.`,
    ameaca_verbal: () => o.gatilho === "fala em tom elevado" ? `Fala em tom elevado (${(o.dbfs-o.base_dbfs).toFixed(0)} dB acima do normal).` : `Palavra-gatilho "${o.gatilho}" na transcrição local.`,
    acesso_divergente: () => `${o.pessoas} pessoas cruzaram o portão para ${o.reconhecimentos} rosto(s) reconhecido(s).`,
    camera_offline: () => `Sem imagem da câmera (${o.fonte||""}).`,
    camera_congelada: () => "Imagem parada ou obstruída.",
    audio_indisponivel: () => o.dica || "O stream não traz áudio.",
    catraca_offline: () => `Sem resposta do terminal ${o.host||""}: ${o.erro||""}`,
  }[t]; if (m) out.push(m()); };
  add(a.type, d); for (const k in d) if (k.startsWith("fusao_")) add(k.slice(6), d[k]);
  return out;
}
function whyLevel(a, cam) {
  const d = a.detail || {};
  if (d.fusao) return d.fusao;
  if (a.severity === "tecnica") return "Alerta técnico: enquanto não for resolvido, este equipamento fica fora da análise. Isso não conta como \"sem eventos\".";
  if (a.sources === "acesso") return "Mais pessoas cruzaram o portão do que rostos reconhecidos. O aviso aos responsáveis ficou retido até a portaria decidir.";
  const base = `Severidade padrão de "${anName(a.type)}": ${SEV[a.severity]}.`;
  if (a.sources === "video") return base + (cam.audio ? " Sem corroboração do áudio no mesmo intervalo; vídeo e áudio juntos elevariam para Crítica." : " Áudio não autorizado neste ambiente.");
  if (a.sources === "audio") return base + " Só áudio: pode ser atividade animada. Com vídeo no mesmo intervalo, viraria Crítica.";
  return base;
}

/* ================= ACESSO E FAMÍLIAS ================= */
let ACC = [];
const RES = {aguardando_camera:["Aguardando câmera","blue"],validado:["Aviso enviado","ok"],retido:["Retido: mais pessoas que rostos","warn"],retido_sem_camera:["Retido: câmera offline","warn"],
  sem_passagem:["Sem passagem","off"],nao_identificado:["Rosto não identificado","off"],duplicado:["Duplicado, sem novo aviso","off"],sem_cadastro:["Sem cadastro/telefone","bad"],liberado:["Liberado pela portaria","lil"],descartado:["Descartado","off"]};
const SP = {"Concluído":"ok","Atenção":"warn","Falhou":"bad","Não ocorreu":"off","Aguardando":"blue"};
const nomeE = e => e.student_name || (e.event_code===7 ? `ID ${e.user_id} (sem cadastro)` : "Rosto não identificado");
function passos(e) {
  const s = [], r = e.result;
  s.push(e.event_code===7 ? ["Terminal reconheceu o rosto",`${e.device_name}, ${hms(e.ts)}, ${SENT(e.sentido)}`,"Concluído"] : ["Terminal não reconheceu",`${e.device_name}, ${hms(e.ts)}, evento ${e.event_code}`,"Atenção"]);
  if (r==="nao_identificado") return s.concat([["Câmera confirmou a passagem","Não avaliado","Não ocorreu"],["Regras do fluxo","A portaria verifica a pessoa","Atenção"],["WhatsApp","Nenhum aviso","Não ocorreu"]]);
  s.push(r==="aguardando_camera" ? ["Câmera confirmou a passagem","Aguardando a passagem pela linha","Aguardando"]
    : r==="retido_sem_camera" ? ["Câmera confirmou a passagem","Câmera do portão offline","Atenção"]
    : r==="sem_passagem" ? ["Câmera confirmou a passagem","Ninguém cruzou: reconhecimento sem passagem","Não ocorreu"]
    : r==="retido" ? ["Câmera confirmou a passagem",`${e.crossings} pessoas cruzaram com um só reconhecimento`,"Atenção"]
    : ["Câmera confirmou a passagem", e.crossings!=null ? `${e.crossings} pessoa cruzou no sentido de ${SENT(e.sentido)}` : (e.note||"Validado pelo terminal"),"Concluído"]);
  const reg = {aguardando_camera:["Aguarda a câmera","Aguardando"],retido:["Aviso retido: a portaria confirma quem passou","Atenção"],retido_sem_camera:["Aviso retido até a portaria confirmar","Atenção"],
    sem_passagem:["Sem passagem validada, nenhum aviso é gerado","Concluído"],duplicado:["Aviso já enviado há poucos minutos","Concluído"],sem_cadastro:["Aluno sem telefone do responsável","Falhou"],
    liberado:["Liberado manualmente pela portaria","Concluído"],descartado:["Descartado pela portaria","Concluído"]}[r] || ["Sem repetição, responsável cadastrado","Concluído"];
  s.push(["Regras do fluxo", reg[0], reg[1]]);
  const w = e.wa_status;
  s.push(w==="simulado" ? ["Aviso à família", (e.wa_detail||"") + ", modo simulado (nada foi enviado)","Concluído"] : ["enviada","entregue","lida"].includes(w) ? ["Aviso à família",`${e.wa_detail||""}, ${w}`,"Concluído"]
    : w==="falhou" ? ["Aviso à família", e.wa_detail||"Falha no envio","Falhou"] : ["Aviso à família", e.note && (e.note.includes("desligado")||e.note.includes("contato")) ? e.note : "Nenhum aviso", ["aguardando_camera","retido","retido_sem_camera"].includes(r) ? "Aguardando" : "Não ocorreu"]);
  return s;
}
PAGES.acesso = {
  async mount(el) {
    el.innerHTML = header("Acesso e famílias", "O terminal reconhece o rosto, a câmera confirma a passagem e o responsável recebe o aviso de entrada e de saída") + `
      <ol class="flow"><li><span class="n">1</span><span class="d"><strong>Terminal reconhece o rosto</strong>A comparação fica no terminal; só ID, horário e sentido chegam aqui.</span></li>
      <li><span class="n">2</span><span class="d"><strong>Câmera confirma a passagem</strong>Conta quem cruzou a linha e o sentido, sem identificar ninguém.</span></li>
      <li><span class="n">3</span><span class="d"><strong>Regras validam</strong>Duplicidade, cadastro do responsável e divergências.</span></li>
      <li><span class="n">4</span><span class="d"><strong>Aviso ao responsável</strong>"Chegou à escola" ou "saiu da escola" por ${CANAL[(K.mensageria||{}).familias]||"WhatsApp"}, para até dois responsáveis.</span></li></ol>
      <div class="kpis" id="kB"></div>
      <div class="row"><section class="card col1"><div class="sp"><div><h2>Entradas e saídas de hoje</h2><p class="muted" style="margin:2px 0 0">Selecione para ver o caminho do aviso</p></div>
        <label class="muted">Mostrar <select id="fsent"><option value="">todas</option><option value="entrada">entradas</option><option value="saida">saídas</option><option value="acao">precisam de ação</option></select></label></div>
        <div class="lst" id="elist"></div></section>
      <section class="card col2" id="edet" aria-live="polite"></section></div>`;
    $("#fsent").onchange = () => this.render();
    await this.refresh();
  },
  async refresh() {
    ACC = await api("/api/access?limit=300");
    $("#kB").innerHTML = kpi("Entradas", K.entradas, "reconhecidas hoje") + kpi("Saídas", K.saidas, "reconhecidas hoje")
      + kpi("Passagem confirmada", `${K.acessos_validados} de ${K.acessos_reconhecidos}`, "pela câmera do portão")
      + kpi("Avisos às famílias", K.avisos_enviados, CANAL[(K.mensageria||{}).familias] || "WhatsApp") + kpi("Precisam de ação", K.acessos_acao, "portaria ou secretaria");
    this.render();
  },
  render() {
    const f = $("#fsent").value;
    const L = ACC.filter(e => !f || (f==="acao" ? (["retido","retido_sem_camera"].includes(e.result) || e.wa_status==="falhou") : e.sentido===f));
    if ((selE === null || !ACC.some(e => e.id === selE)) && L.length) selE = L[0].id;
    $("#elist").innerHTML = L.length ? L.map(e => { const r = RES[e.result] || [e.result,"off"];
      return `<button class="item ${e.id===selE?"sel":""}" data-id="${e.id}"><span class="sp"><span class="t15">${esc(nomeE(e))}${e.turma?", "+esc(e.turma):""}</span><span class="muted">${hhmm(e.ts)}</span></span>
        <span class="muted">${e.sentido==="saida"?"Saída":"Entrada"}, ${esc(e.device_name)}, câmera: ${e.crossings==null?"—":e.crossings+" pessoa(s)"}</span><span class="pill ${r[1]}">${r[0]}</span></button>`; }).join("")
      : '<p class="muted">Nenhum evento dos terminais neste filtro.</p>';
    $$("#elist .item").forEach(b => b.onclick = () => { selE = +b.dataset.id; this.render(); });
    const e = ACC.find(x => x.id === selE), box = $("#edet");
    if (!e) { box.innerHTML = '<p class="muted">Nenhum evento selecionado.</p>'; return; }
    const r = RES[e.result] || [e.result,"off"], acts = [];
    if (["retido","retido_sem_camera","sem_passagem"].includes(e.result)) acts.push(["liberar","Portaria confirmou: liberar aviso","pri"],["descartar","Descartar aviso",""]);
    if (e.wa_status==="falhou") acts.push(["reenviar","Tentar de novo","pri"]);
    const msgs = e.mensagens || [];
    box.innerHTML = `<div class="sp" style="align-items:flex-start;flex-wrap:wrap"><div><h2 style="font-size:20px">${esc(nomeE(e))}${e.turma?", "+esc(e.turma):""}</h2>
        <p class="muted" style="margin:4px 0 0;font-size:14px">${e.sentido==="saida"?"Saída":"Entrada"} às ${hms(e.ts)}, ${esc(e.device_name)}, ID ${esc(e.user_id)}</p></div><span class="pill ${r[1]}">${r[0]}</span></div>
      <ol class="steps">${passos(e).map(p=>`<li><span class="d"><strong>${p[0]}</strong>${esc(p[1])}</span><span class="pill ${SP[p[2]]}">${p[2]}</span></li>`).join("")}</ol>
      ${msgs.length ? msgs.map(m=>`<div style="display:flex;flex-direction:column;gap:6px"><div class="muted" style="font-size:12px">${m.canal==="telegram"?"Telegram":"WhatsApp"}, ${esc(m.canal==="telegram"?"responsável vinculado":m.destino)}, ${esc(m.status)}</div><div class="wa" style="font-size:14px">${esc(m.corpo)}</div></div>`).join("") : `<div class="graybox">Nenhum aviso foi gerado para este evento.</div>`}
      ${acts.length ? `<div class="btns">${acts.map(([a,l,c])=>`<button class="btn ${c}" data-a="${a}">${l}</button>`).join("")}</div>` : ""}
      ${e.note ? `<p class="muted" style="margin:0">Observação: ${esc(e.note)}</p>` : ""}`;
    $$("[data-a]", box).forEach(b => b.onclick = async () => { await api(`/api/access/${e.id}/action`, {method:"POST", body:{action:b.dataset.a}}); toast("Ação registrada."); this.refresh(); });
  }
};

/* ================= AO VIVO ================= */
PAGES.aovivo = {
  async mount(el) {
    el.innerHTML = header("Ao vivo", "") + `<div id="kC"></div><div class="live" id="live"></div>`;
    $("#live").onclick = e => { const b = e.target.closest("[data-escuta]"); if (b) escutaTeste(b.dataset.escuta, b.dataset.nome); };
    await this.refresh();
  },
  async refresh() {
    const cams = (await api("/api/cameras")).filter(c => c.enabled), m = K.motor || {}, t = Date.now();
    $("#kC").innerHTML = "";
    $("#live").innerHTML = cams.map(c => { const s = c.status || {}, on = Object.entries(c.analytics||{}).filter(([k,v])=>v.on).map(([k])=>anName(k));
      const dg = s.diagnostico || {};
      return `<div class="card livec">
      <img src="/api/cameras/${encodeURIComponent(c.id)}/snapshot.jpg?t=${t}" alt="Imagem ao vivo: ${esc(c.nome)}" onerror="this.onerror=null;this.src=PIX">
      <div class="sp"><b>${dot(vs(s.video))}${esc(c.nome)}</b><span class="muted">${s.video==="online" ? `${s.pessoas??0} pessoa(s)` : esc(stLabel(s.video))}</span></div>
      ${s.objetos_vistos ? `<div class="m12">Vendo agora: ${esc(s.objetos_vistos)}</div>` : ""}
      ${`<div class="liveinfo">
        <div class="poprow"><span>Vídeo</span><b>${esc(stLabel(s.video))}${s.resolucao ? `, ${esc(s.resolucao)}` : ""}${s.reconexoes ? `, reabriu ${s.reconexoes}x` : ""}</b></div>
        <div class="poprow"><span>Áudio</span><b>${esc(c.audio ? stLabel(s.audio) : "Não autorizado")}${s.audio_db!=null&&s.audio==="ativo"?`, ${s.audio_db} dBFS`:""}</b></div>
        <div class="poprow"><span>Esqueleto (pose)</span><b>${s.esqueleto ?? 0} de ${s.pessoas ?? 0} pessoa(s)</b></div>
        ${dg.objeto ? `<div class="poprow"><span>Objeto perigoso</span><b>${esc(dg.objeto)}</b></div>` : ""}
        ${dg.celular ? `<div class="poprow"><span>Uso de celular</span><b>${esc(dg.celular)}</b></div>` : ""}
        ${dg.fumo ? `<div class="poprow"><span>Vape (gesto)</span><b>${esc(dg.fumo)}</b></div>` : ""}
        ${dg.vape_obj ? `<div class="poprow"><span>Vape (objeto)</span><b>${esc(dg.vape_obj)}</b></div>` : ""}
        ${dg.maos ? `<div class="poprow"><span>Mãos</span><b>${esc(dg.maos)}</b></div>` : ""}
        <div class="poprow"><span>Detector de objetos</span><b>${esc((K.motor||{}).objetos || "carregando")}</b></div>
        ${s.menor_pessoa_px ? `<div class="poprow"><span>Menor pessoa</span><b>${s.menor_pessoa_px} px${s.menor_pessoa_px < 60 ? " (aumente o alcance)" : ""}</b></div>` : ""}
        <div class="m12">${on.length} analítico(s): ${esc(on.join(", ")) || "nenhum"}</div>
        ${s.ultima_fala ? `<div class="ln"><b>Última fala:</b> ${esc(s.ultima_fala)}</div>` : ""}
        ${s.audio==="ativo" ? `<div><button class="btn sm" data-escuta="${esc(c.id)}" data-nome="${esc(c.nome)}">Testar escuta</button></div>` : ""}
        ${s.erro ? `<div class="err">${esc(s.erro)}</div>` : ""}</div>`}</div>`; }).join("") || '<p class="muted">Nenhuma câmera ativa. Cadastre em Câmeras.</p>';
  }
};

async function escutaTeste(id, nome) {
  const m = document.createElement("div"); m.className = "modal";
  m.innerHTML = `<div class="box sm" role="dialog" aria-label="Teste de escuta"><div class="sp"><h2>Teste de escuta: ${esc(nome)}</h2><button class="btn sm" data-x>Fechar</button></div>
    <p class="muted" style="margin:0">Transcrevendo os últimos 20 segundos do microfone desta câmera, com e sem a limpeza de áudio. Leva alguns segundos.</p><div id="esRes"></div></div>`;
  document.body.appendChild(m);
  m.onclick = e => { if (e.target === m || e.target.closest("[data-x]")) m.remove(); };
  try {
    const r = await api(`/api/cameras/${encodeURIComponent(id)}/escuta_teste`, {method:"POST"});
    const bloco = (t, x) => `<div class="iabox"><div class="sp"><b>${t}</b><span class="muted">confiança ${Math.round((x.confianca||0)*100)}%</span></div>
      <audio controls src="${x.audio}"></audio><div class="graybox">${x.texto ? esc(x.texto) : "<i>Nada foi entendido neste trecho.</i>"}</div></div>`;
    $("#esRes", m).innerHTML = `<div class="form">${bloco("Como o sistema ouve agora (áudio limpo)", r.limpo)}${bloco("Áudio original da câmera", r.original)}
      <p class="muted" style="margin:0">Modelo ${esc(r.modelo)}, ${r.segundos} s de áudio, volume médio ${r.nivel_dbfs} dBFS, pico ${r.pico_dbfs} dBFS${r.codec&&r.codec.codec ? `, codec ${esc(r.codec.codec)} ${esc(r.codec.sample_rate||"")} Hz` : ""}.</p>
      ${(r.dicas||[]).map(d => `<div class="banner">${esc(d)}</div>`).join("")}
      <p class="muted" style="margin:0">Se você não entende a fala ouvindo o áudio original, a transcrição também não vai entender: o ganho está no microfone e na configuração da câmera.</p></div>`;
  } catch (e) { $("#esRes", m).innerHTML = `<p class="err">${esc(e.message || e)}</p>`; }
}

/* ================= CADASTRO DE CÂMERAS ================= */
PAGES.cameras = {
  async mount(el) {
    el.innerHTML = header("Câmeras", "",
      `<button class="btn pri" id="novaCam">Nova câmera</button>`) + `<section class="card flat"><div class="scroll"><table>
      <thead><tr><th>Câmera</th><th>Status</th><th>Analíticos</th><th>Ativa</th><th></th></tr></thead><tbody id="ctb"></tbody></table></div></section>`;
    $("#novaCam").onclick = () => cameraForm(null);
    await this.refresh();
  },
  async refresh() {
    const cams = await api("/api/cameras");
    $("#ctb").innerHTML = cams.map(c => { const an = Object.entries(c.analytics||{}).filter(([,v]) => v.on), s = c.status || {};
      const tipo = /^webcam:/.test(c.source||"") ? "Webcam do Mac" : (/^rtsp/.test(c.source||"") ? "Câmera RTSP" : (/\.(jpe?g|png|bmp|webp)$/i.test(c.source||"") ? "Imagem (upload)" : "Vídeo (upload)"));
      return `<tr><td><b>${esc(c.nome)}</b><br><span class="m12">${tipo}</span></td>
        <td>${dot(vs(s.video))}${esc(stLabel(s.video))}${c.audio ? `<br><span class="m12">Áudio: ${esc(stLabel(s.audio))}</span>` : ""}</td>
        <td>${an.length ? `${an.length} ligado(s)` : '<span class="muted">Nenhum</span>'}</td>
        <td><label class="switch"><input type="checkbox" data-tog="${esc(c.id)}" ${c.enabled?"checked":""} aria-label="Câmera ativa"></label></td>
        <td class="btns" style="text-align:right"><button class="btn sm" data-ed="${esc(c.id)}">Editar</button><button class="btn sm ghost danger" data-del="${esc(c.id)}">Remover</button></td></tr>`; }).join("")
      || '<tr><td colspan="5" class="muted">Nenhuma câmera cadastrada.</td></tr>';
    $$("[data-ed]").forEach(b => b.onclick = () => cameraForm(cams.find(c => c.id === b.dataset.ed)));
    $$("[data-del]").forEach(b => b.onclick = async () => { if (!confirm("Remover esta câmera? Os alertas antigos continuam no histórico.")) return; await api(`/api/cameras/${b.dataset.del}`, {method:"DELETE"}); toast("Câmera removida."); this.refresh(); });
    $$("[data-tog]").forEach(i => i.onchange = async () => { await api(`/api/cameras/${i.dataset.tog}`, {method:"PUT", body:{enabled:i.checked}}); toast(i.checked ? "Câmera ativada." : "Câmera desativada."); this.refresh(); });
  }
};

function cameraForm(cam) {
  const isNew = !cam;
  const D = cam ? clone(cam) : {nome:"", source:"", fps:4, audio:false, enabled:true, analytics:{}, geometry:{linha:null, zonas:[]}};
  D.geometry = D.geometry || {}; D.geometry.zonas = D.geometry.zonas || [];
  for (const a of CAT.analytics) {
    const cur = D.analytics[a.id] || {};
    D.analytics[a.id] = {on: !!cur.on, vlm: cur.vlm || a.vlm_padrao, params: Object.assign(Object.fromEntries(a.params.map(p=>[p.k,p.padrao])), cur.params || {})};
  }
  let tool = null, pts = [], bg = cam ? `/api/cameras/${encodeURIComponent(cam.id)}/snapshot.jpg?t=${Date.now()}` : "";
  const box = openModal(`
    <div class="sp"><h2 style="font-size:20px">${isNew ? "Nova câmera" : "Editar câmera: " + esc(cam.nome)}</h2><button class="btn sm" id="fx" aria-label="Fechar">Fechar</button></div>
    <div class="fgrid">
      <label class="fld"><span>Nome</span><input type="text" id="f_nome" value="${esc(D.nome)}" placeholder="Sala 07"></label>
      <label class="fld"><span>Fonte</span><select id="f_kind"><option value="rtsp">Câmera IP (RTSP)</option><option value="webcam" ${String(D.source).startsWith("webcam:")?"selected":""}>Webcam e microfone deste Mac (teste)</option><option value="arquivo" ${ehArquivo(D.source)?"selected":""}>Vídeo ou imagem (upload)</option></select></label>
      <div class="fld hide" id="f_arq_box" style="grid-column:span 2"><span>Arquivo</span>
        <div class="upl"><label class="btn" for="f_arq">Escolher vídeo ou imagem</label><input type="file" id="f_arq" accept="video/*,image/*,.mp4,.mov,.m4v,.avi,.mkv,.webm,.jpg,.jpeg,.png,.bmp,.webp" class="vh">
          <span class="muted" id="f_arq_nome">${ehArquivo(D.source) ? esc(String(D.source).split("/").pop()) : "Nenhum arquivo"}</span></div>
        <small>O vídeo roda em repetição, como se fosse uma câmera. Imagem fica parada na tela. Bom para testar analíticos sem câmera. Até 2 GB.</small></div>
      <label class="fld" id="f_rtsp_box" style="grid-column:span 2"><span>Endereço RTSP</span><input type="text" id="f_src" value="${esc(cam && !String(cam.source).startsWith("webcam:") && !ehArquivo(cam.source) ? cam.source_mask : "")}" placeholder="rtsp://usuario:senha@192.168.1.120:554/Streaming/Channels/102">
        <small>Use o substream. Para manter a senha atual, não altere o endereço mascarado.</small></label>
      <label class="fld hide" id="f_wv_box"><span>Câmera do Mac</span><select id="f_wv"><option value="0">Procurando câmeras...</option></select>
        <small id="f_wv_note"></small></label>
      <label class="fld hide" id="f_wm_box"><span>Microfone do Mac</span><select id="f_wm"><option value="0">Microfone 0</option><option value="none">Sem microfone</option></select>
        <small>Na primeira vez, o Mac pede permissão de câmera e microfone para o Terminal.</small></label>
      <label class="fld"><span>Alcance da detecção</span><select id="f_alc">${Object.entries(CAT.alcances||{normal:"Normal"}).map(([k,l])=>`<option value="${k}" ${(D.alcance||"normal")===k?"selected":""}>${esc(l)}</option>`).join("")}</select>
        <small>Mais alcance = pessoas e objetos menores detectados, mais uso do Mac. Para longe, use o stream principal (alta resolução).</small></label>
      <label class="fld"><span>Detector de pessoas</span><select id="f_pdet"><option value="yolo" ${(D.detector_pessoas||"yolo")!=="rfdetr"?"selected":""}>YOLO26 com esqueleto (salas, pátio, corredores)</option><option value="rfdetr" ${D.detector_pessoas==="rfdetr"?"selected":""}>RF-DETR só caixas (portão, contagem, lotação)</option></select>
        <small id="f_pdet_w">RF-DETR conta melhor pessoas pequenas e sobrepostas, mas sem esqueleto: queda, briga, perseguição e fumo por gesto não funcionam nesta câmera.</small></label>
      <label class="fld"><span>Quadros por segundo analisados</span><select id="f_fps">${[1,2,4,6,8,10,15].map(v=>`<option ${+D.fps===v?"selected":""}>${v}</option>`).join("")}</select><small>Portão: 8. Salas e corredores: 4.</small></label>
    </div>
    <div class="btns"><label class="switch"><input type="checkbox" id="f_audio" ${D.audio?"checked":""}> Áudio autorizado neste ambiente</label>
      <label class="switch"><input type="checkbox" id="f_en" ${D.enabled?"checked":""}> Câmera ativa</label>
      <button class="btn sm" id="ftest" type="button">Testar conexão</button><span id="ftres" class="muted" role="status"></span></div>

    <div class="sec"><h3>Linha do portão e zonas</h3>
      <p class="muted" style="margin:0">Clique na imagem para desenhar. A linha conta passagens e confirma os terminais faciais. As zonas ativam os analíticos de área.</p>
      <div class="row" style="gap:16px">
        <div style="flex:3 1 420px;min-width:0;display:flex;flex-direction:column;gap:8px">
          <div class="editor" id="ged"><img id="gimg" alt="" ${bg?`src="${bg}"`:""}><svg id="gsvg" viewBox="0 0 1000 562.5" preserveAspectRatio="none"></svg><div class="hint" id="ghint">Teste a conexão para carregar a imagem.</div></div>
          <div class="btns"><button class="btn sm" id="tLine" type="button">Desenhar linha</button><button class="btn sm" id="tZone" type="button">Desenhar zona</button>
            <button class="btn sm pri hide" id="tDone" type="button">Concluir zona</button><button class="btn sm" id="tCancel" type="button">Cancelar desenho</button><button class="btn sm danger" id="tClrLine" type="button">Apagar linha</button></div>
        </div>
        <div style="flex:2 1 300px;min-width:0;display:flex;flex-direction:column;gap:10px">
          <label class="fld"><span>Quem ENTRA se move na imagem para</span><select id="g_ent">${["direita","esquerda","descendo","subindo"].map(v=>`<option ${D.geometry.linha&&D.geometry.linha.entrada===v?"selected":""}>${v}</option>`).join("")}</select></label>
          <div class="scroll"><table class="ztable"><thead><tr><th>Zona</th><th>Tipo</th><th>Horários</th><th>Seg.</th><th></th></tr></thead><tbody id="ztb"></tbody></table></div>
        </div>
      </div>
    </div>

    <div class="sec"><h3>Analíticos</h3>
      <p class="muted" style="margin:0">Etapa 1 é sempre a heurística. Escolha o que a IA faz depois: <b>Desligada</b> (só heurística), <b>Automática</b> (analisa todo disparo) ou <b>Manual</b> (botão "Analisar com IA" no alerta).</p>
      <div id="anl"></div></div>
    <p class="err" id="ferr" role="alert"></p>
    <div class="btns" style="justify-content:flex-end"><button class="btn" id="fcancel" type="button">Cancelar</button><button class="btn pri" id="fsave" type="button">${isNew?"Cadastrar câmera":"Salvar alterações"}</button></div>`);

  const svg = $("#gsvg", box), img = $("#gimg", box);
  const wcur = String(D.source).match(/^webcam:(\d+)(?:\?mic=(\d+|none))?/);
  let arqSrc = ehArquivo(D.source) ? D.source : "";
  async function setKind() {
    const kind = $("#f_kind", box).value, web = kind === "webcam", arq = kind === "arquivo";
    $("#f_rtsp_box", box).classList.toggle("hide", web || arq); $("#f_wv_box", box).classList.toggle("hide", !web); $("#f_wm_box", box).classList.toggle("hide", !web);
    $("#f_arq_box", box).classList.toggle("hide", !arq);
    if (web && !setKind.loaded) { setKind.loaded = true;
      try { const dv = await api("/api/av/devices");
        // Fonte "Webcam e microfone deste Mac": só a câmera e o microfone do próprio Mac
        // Fonte "Webcam e microfone deste Mac": só a câmera e o microfone do próprio Mac.
        // Se o nome não for reconhecido (ou o servidor ainda não foi reiniciado), mostra as câmeras físicas encontradas.
        let adivinhou = false;
        const doMac = list => { list = list || []; if (!list.some(d => d.tipo)) { adivinhou = adivinhou || list.length > 0; return list; }
          const m = list.filter(d => d.tipo === "integrada"); if (m.length) return m;
          const o = list.filter(d => d.tipo !== "oculto"); adivinhou = adivinhou || o.length > 0; return o; };
        const vids = doMac(dv.video), mics = doMac(dv.audio);
        $("#f_wv", box).innerHTML = vids.length ? vids.map(d=>`<option value="${d.index}">${esc(d.nome)}</option>`).join("") : '<option value="">Nenhuma câmera encontrada</option>';
        $("#f_wm", box).innerHTML = mics.map(d=>`<option value="${d.index}">${esc(d.nome)}</option>`).join("") + '<option value="none">Sem microfone</option>';
        if (wcur) { if (vids.some(d => String(d.index) === wcur[1])) $("#f_wv", box).value = wcur[1];
                    const mc = wcur[2] ?? "none"; if (mc === "none" || mics.some(d => String(d.index) === mc)) $("#f_wm", box).value = mc; }
        $("#f_wv_note", box).textContent = dv.aviso ? dv.aviso
          : !vids.length ? "O Mac não listou nenhuma câmera. Feche apps que usam a câmera e confira Ajustes › Privacidade e Segurança › Câmera › Terminal."
          : adivinhou ? "Não reconheci pelo nome qual é a câmera embutida; escolha a do Mac na lista." : "";
        if (dv.aviso) toast(dv.aviso);
      } catch (e) { toast(e.message); } }
    if (web) { $("#f_audio", box).checked = $("#f_wm", box).value !== "none"; D.audio = $("#f_audio", box).checked; if (renderAn.ready) renderAn(); }
  }
  const sourceValue = () => { const k = $("#f_kind", box).value;
    return k === "webcam" ? `webcam:${$("#f_wv", box).value}?mic=${$("#f_wm", box).value}` : (k === "arquivo" ? arqSrc : $("#f_src", box).value.trim()); };
  $("#f_arq", box).onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    const nomeEl = $("#f_arq_nome", box);
    nomeEl.textContent = `Enviando ${f.name} (${(f.size/1048576).toFixed(1)} MB)...`;
    const fd = new FormData(); fd.append("arquivo", f);
    try {
      const r = await fetch("/api/midias", {method: "POST", body: fd, credentials: "same-origin"});
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || `Falha no envio (${r.status})`);
      arqSrc = j.source;
      nomeEl.textContent = `${j.nome}: ${j.tipo === "imagem" ? "imagem" : "vídeo"}, ${j.mb} MB${j.tipo === "video" ? (j.audio ? ", com áudio" : ", sem áudio") : ""}`;
      $("#f_audio", box).checked = !!j.audio; D.audio = !!j.audio; if (renderAn.ready) renderAn();
      if (!$("#f_nome", box).value.trim()) $("#f_nome", box).value = j.nome.replace(/\.[^.]+$/, "").slice(0, 40);
      toast("Arquivo enviado. Clique em Testar ou salve a câmera.");
    } catch (er) { arqSrc = ""; nomeEl.textContent = "Nenhum arquivo"; toast(er.message); }
    e.target.value = "";
  };
  $("#f_kind", box).onchange = setKind;
  $("#f_wm", box).onchange = setKind;
  img.onload = () => { $("#ghint", box).textContent = tool ? $("#ghint", box).textContent : "Escolha Desenhar linha ou Desenhar zona."; };
  img.onerror = () => { img.removeAttribute("src"); };
  const P = (x, y) => `${(x*1000).toFixed(1)},${(y*562.5).toFixed(1)}`;
  const ZC = {restrita:"#E5484D", saida:"#F59E0B", reservada:"#A78BFA", contagem:"#4BA3FF"};
  function drawGeo() {
    let s = "";
    for (const z of D.geometry.zonas) s += `<polygon points="${z.poligono.map(p=>P(p[0],p[1])).join(" ")}" fill="${ZC[z.tipo]||"#fff"}33" stroke="${ZC[z.tipo]||"#fff"}" stroke-width="3"/><text x="${z.poligono[0][0]*1000+6}" y="${z.poligono[0][1]*562.5+20}" fill="#fff" font-size="20" font-family="Inter">${esc(z.nome)}</text>`;
    const L = D.geometry.linha;
    if (L) { s += `<line x1="${L.p1[0]*1000}" y1="${L.p1[1]*562.5}" x2="${L.p2[0]*1000}" y2="${L.p2[1]*562.5}" stroke="#B6A4F0" stroke-width="5"/>`;
      const mx = (L.p1[0]+L.p2[0])/2*1000, my = (L.p1[1]+L.p2[1])/2*562.5, ar = {direita:[60,0],esquerda:[-60,0],descendo:[0,60],subindo:[0,-60]}[L.entrada||"direita"];
      s += `<line x1="${mx}" y1="${my}" x2="${mx+ar[0]}" y2="${my+ar[1]}" stroke="#22C55E" stroke-width="5" marker-end="url(#arr)"/><text x="${mx+ar[0]+6}" y="${my+ar[1]}" fill="#22C55E" font-size="22" font-family="Inter">entrada</text>`; }
    if (pts.length) s += `<polyline points="${pts.map(p=>P(p[0],p[1])).join(" ")}" fill="none" stroke="#fff" stroke-width="3" stroke-dasharray="8 6"/>` + pts.map(p=>`<circle cx="${p[0]*1000}" cy="${p[1]*562.5}" r="7" fill="#fff"/>`).join("");
    svg.innerHTML = `<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="4" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#22C55E"/></marker></defs>` + s;
    $("#ztb", box).innerHTML = D.geometry.zonas.map((z,i) => `<tr><td><input type="text" data-zi="${i}" data-zk="nome" value="${esc(z.nome)}" aria-label="Nome da zona"></td>
      <td><select data-zi="${i}" data-zk="tipo" aria-label="Tipo">${CAT.zone_types.map(([k,l])=>`<option value="${k}" ${z.tipo===k?"selected":""}>${l}</option>`).join("")}</select></td>
      <td><input type="text" data-zi="${i}" data-zk="horarios" value="${esc(z.horarios||"")}" placeholder="sempre" aria-label="Horários"></td>
      <td><input type="number" style="width:70px" data-zi="${i}" data-zk="duracao_s" value="${z.duracao_s??5}" aria-label="Duração mínima"></td>
      <td><button class="btn sm danger" data-zdel="${i}" type="button" aria-label="Remover zona">×</button></td></tr>`).join("") || '<tr><td colspan="5" class="muted">Nenhuma zona.</td></tr>';
    $$("[data-zk]", box).forEach(inp => inp.onchange = () => { const z = D.geometry.zonas[+inp.dataset.zi]; z[inp.dataset.zk] = inp.dataset.zk==="duracao_s" ? +inp.value : inp.value; drawGeo(); renderAn(); });
    $$("[data-zdel]", box).forEach(b => b.onclick = () => { D.geometry.zonas.splice(+b.dataset.zdel,1); drawGeo(); renderAn(); });
  }
  function setTool(t) { tool = t; pts = []; $("#tDone", box).classList.toggle("hide", t !== "zone");
    $("#ghint", box).textContent = t==="line" ? "Clique no início e no fim da linha." : t==="zone" ? "Clique nos cantos da zona e depois em Concluir zona." : "Escolha Desenhar linha ou Desenhar zona."; drawGeo(); }
  $("#ged", box).addEventListener("click", ev => {
    if (!tool) return;
    const r = $("#ged", box).getBoundingClientRect(), p = [+(((ev.clientX-r.left)/r.width).toFixed(3)), +(((ev.clientY-r.top)/r.height).toFixed(3))];
    pts.push(p);
    if (tool === "line" && pts.length === 2) { D.geometry.linha = {p1:pts[0], p2:pts[1], entrada:$("#g_ent", box).value}; setTool(null); renderAn(); return; }
    drawGeo();
  });
  $("#tLine", box).onclick = () => setTool("line");
  $("#tZone", box).onclick = () => setTool("zone");
  $("#tCancel", box).onclick = () => setTool(null);
  $("#tClrLine", box).onclick = () => { D.geometry.linha = null; drawGeo(); renderAn(); };
  $("#tDone", box).onclick = () => { if (pts.length < 3) { toast("A zona precisa de pelo menos 3 pontos."); return; }
    D.geometry.zonas.push({nome:`Zona ${D.geometry.zonas.length+1}`, tipo:"restrita", poligono:pts, horarios:"", duracao_s:5}); setTool(null); renderAn(); };
  $("#g_ent", box).onchange = () => { if (D.geometry.linha) D.geometry.linha.entrada = $("#g_ent", box).value; drawGeo(); };
  $("#f_audio", box).onchange = () => { D.audio = $("#f_audio", box).checked; renderAn(); };

  function renderAn() {
    const groups = [...new Set(CAT.analytics.map(a => a.grupo))];
    $("#anl", box).innerHTML = groups.map(g => `<div class="an-grp"><h4>${esc(g)}</h4>${CAT.analytics.filter(a=>a.grupo===g).map(a => { const c = D.analytics[a.id];
      let warn = "";
      if (a.requer === "linha" && !D.geometry.linha) warn = "Desenhe a linha do portão acima.";
      if (a.requer && a.requer.startsWith("zona:") && !D.geometry.zonas.some(z=>z.tipo===a.requer.slice(5))) warn = `Desenhe uma zona do tipo ${CAT.zone_types.find(z=>z[0]===a.requer.slice(5))[1]}.`;
      if (a.fonte === "audio" && !D.audio) warn = "Requer áudio autorizado nesta câmera.";
      else if (a.id === "palavra_chave" && K.transcricao && K.transcricao.estado === "indisponível") warn = "Transcrição indisponível: rode pip install faster-whisper e reinicie.";
      const iaOk = !a.sem_alerta;
      return `<div class="an ${c.on?"on":""}"><div class="top"><label class="switch"><input type="checkbox" data-on="${a.id}" ${c.on?"checked":""}> <b>${esc(a.nome)}</b></label>
        ${iaOk ? `<div style="display:flex;align-items:center;gap:8px"><span class="muted">IA</span><div class="seg" role="group" aria-label="Modo da IA para ${esc(a.nome)}">${["off","auto","manual"].map(m=>`<button type="button" data-vlm="${a.id}" data-m="${m}" class="${c.vlm===m?"on":""}" aria-pressed="${c.vlm===m}">${VLM[m]}</button>`).join("")}</div></div>` : `<span class="muted">sem alerta próprio</span>`}</div>
        <div class="desc">${esc(a.descricao)}, severidade padrão ${SEV[a.sev]}${a.modelo==="objetos"?", usa o detector de objetos":""}</div>
        ${warn && c.on ? `<div class="err" style="font-size:12px">${esc(warn)}</div>` : ""}
        ${c.on && a.params.length ? `<div class="pgrid">${a.params.map(p=>`<label class="fld" ${p.k==="palavras"?'style="grid-column:span 2"':""}><span>${esc(p.nome)}</span><input type="${p.tipo==="text"?"text":"number"}" step="${p.tipo==="int"?1:"any"}" data-par="${a.id}" data-k="${p.k}" data-t="${p.tipo}" value="${esc(c.params[p.k])}">${p.ajuda?`<small>${esc(p.ajuda)}</small>`:""}</label>`).join("")}</div>` : ""}
      </div>`; }).join("")}</div>`).join("");
    $$("[data-on]", box).forEach(i => i.onchange = () => { D.analytics[i.dataset.on].on = i.checked; renderAn(); });
    $$("[data-vlm]", box).forEach(b => b.onclick = () => { D.analytics[b.dataset.vlm].vlm = b.dataset.m; renderAn(); });
    $$("[data-par]", box).forEach(i => i.onchange = () => { D.analytics[i.dataset.par].params[i.dataset.k] = i.dataset.t==="text" ? i.value : (i.dataset.t==="int" ? parseInt(i.value||"0") : parseFloat(i.value||"0")); });
  }
  drawGeo(); renderAn(); renderAn.ready = true; setKind();

  $("#ftest", box).onclick = async () => {
    const r = $("#ftres", box); r.textContent = "Testando…"; r.className = "muted";
    try { const t = await api("/api/cameras/test", {method:"POST", body:{source:sourceValue(), id: cam && cam.id}});
      if (!t.ok) { r.textContent = "Falhou: " + (t.erro || "sem vídeo"); r.className = "err"; return; }
      r.textContent = `Vídeo ${t.video}, ${t.audio ? "áudio " + t.audio : "sem áudio"}${t.aviso ? ", " + t.aviso : ""}`; r.className = t.aviso ? "err" : "okmsg";
      if (t.imagem) img.src = t.imagem;
      if (!t.audio && $("#f_audio", box).checked) toast("Atenção: o stream não tem áudio. Ative 'Vídeo e Áudio' na câmera.");
    } catch (e) { r.textContent = e.message; r.className = "err"; }
  };
  $("#fx", box).onclick = closeModal; $("#fcancel", box).onclick = closeModal;
  $("#fsave", box).onclick = async () => {
    D.nome = $("#f_nome", box).value.trim(); D.source = sourceValue(); D.fps = +$("#f_fps", box).value; D.alcance = $("#f_alc", box).value; D.detector_pessoas = $("#f_pdet", box).value;
    D.audio = $("#f_audio", box).checked; D.enabled = $("#f_en", box).checked;
    if (!D.nome || !D.source) { $("#ferr", box).textContent = $("#f_kind", box).value === "arquivo" ? "Preencha o nome e envie um vídeo ou imagem." : "Preencha o nome e a fonte (endereço RTSP ou webcam)."; return; }
    try {
      const body = {nome:D.nome, source:D.source, fps:D.fps, alcance:D.alcance, detector_pessoas:D.detector_pessoas, audio:D.audio, enabled:D.enabled, analytics:D.analytics, geometry:D.geometry};
      if (isNew) await api("/api/cameras", {method:"POST", body}); else await api(`/api/cameras/${cam.id}`, {method:"PUT", body});
      closeModal(); toast(isNew ? "Câmera cadastrada e iniciada." : "Câmera salva e reiniciada."); PAGES.cameras.refresh();
    } catch (e) { $("#ferr", box).textContent = e.message; }
  };
}

/* ================= TERMINAIS ================= */
PAGES.terminais = {
  async mount(el) {
    el.innerHTML = header("Terminais faciais", "Terminais Control iD de entrada e de saída, e a câmera que confirma cada passagem", `<button class="btn pri" id="novoT">+ Novo terminal</button>`) + `
      <section class="card"><div class="scroll"><table><thead><tr><th>Terminal</th><th>Endereço</th><th>Sentido</th><th>Câmera de confirmação</th><th>Status</th><th>Ativo</th><th></th></tr></thead><tbody id="ttb"></tbody></table></div></section>
      <section class="card form" id="regras"></section>
      <section class="card"><h2 style="margin-bottom:6px">Modo Monitor (opcional)</h2><p class="muted" style="margin:0;line-height:1.6">Além da consulta automática, o terminal pode enviar os eventos na hora. No menu do terminal, em Monitor, aponte para
      <b>http://IP_DESTE_COMPUTADOR:${location.port || 80}</b> (caminho <code>/api/notifications</code>). O sistema ignora eventos repetidos.</p></section>`;
    $("#novoT").onclick = () => deviceForm(null);
    const r = await api("/api/settings/acesso");
    $("#regras").innerHTML = `<h2>Regras do acesso</h2><div class="fgrid">
      <label class="fld"><span>Janela para a câmera confirmar (s)</span><input type="number" id="a_jan" value="${r.janela_camera_s}" min="2" max="30"></label>
      <label class="fld"><span>Não repetir aviso do mesmo aluno por (min)</span><input type="number" id="a_dd" value="${r.dedup_minutos}" min="0"></label></div>
      <label class="switch"><input type="checkbox" id="a_ex" ${r.exigir_camera?"checked":""}> Com a câmera do portão offline, reter o aviso para a portaria (recomendado)</label>
      <div class="btns"><button class="btn pri" id="a_sv">Salvar regras</button></div>`;
    $("#a_sv").onclick = async () => { await api("/api/settings/acesso", {method:"PUT", body:{janela_camera_s:+$("#a_jan").value, dedup_minutos:+$("#a_dd").value, exigir_camera:$("#a_ex").checked}}); toast("Regras salvas."); };
    await this.refresh();
  },
  async refresh() {
    const [devs, cams] = await Promise.all([api("/api/devices"), api("/api/cameras")]);
    this.cams = cams;
    $("#ttb").innerHTML = devs.map(d => `<tr><td><b>${esc(d.nome)}</b><br><span class="muted">${esc(d.id)}</span></td><td>${esc(d.host)}</td>
      <td><span class="pill ${d.sentido==="saida"?"blue":"lil"}">${SENT(d.sentido)}</span></td><td>${esc((cams.find(c=>c.id===d.camera_portao)||{}).nome || "— (só o terminal)")}</td>
      <td><span class="pill ${vs(d.status)}">${esc(d.status)}</span></td><td><label class="switch"><input type="checkbox" data-tog="${esc(d.id)}" ${d.enabled?"checked":""} aria-label="Terminal ativo"></label></td>
      <td class="btns" style="justify-content:flex-end"><button class="btn sm" data-ed="${esc(d.id)}">Editar</button><button class="btn sm danger" data-del="${esc(d.id)}">Remover</button></td></tr>`).join("")
      || '<tr><td colspan="7" class="muted">Nenhum terminal cadastrado.</td></tr>';
    $$("#ttb [data-ed]").forEach(b => b.onclick = () => deviceForm(devs.find(d => d.id === b.dataset.ed)));
    $$("#ttb [data-del]").forEach(b => b.onclick = async () => { if (!confirm("Remover este terminal?")) return; await api(`/api/devices/${b.dataset.del}`, {method:"DELETE"}); toast("Terminal removido."); this.refresh(); });
    $$("#ttb [data-tog]").forEach(i => i.onchange = async () => { await api(`/api/devices/${i.dataset.tog}`, {method:"PUT", body:{enabled:i.checked}}); this.refresh(); });
  }
};
function deviceForm(dev) {
  const isNew = !dev, D = dev ? clone(dev) : {nome:"", host:"", login:"admin", password:"", sentido:"entrada", camera_portao:"", poll_s:1, enabled:true, device_id:""};
  const cams = PAGES.terminais.cams || [];
  const box = openModal(`<div class="sp"><h2 style="font-size:20px">${isNew?"Novo terminal facial":"Editar terminal: "+esc(dev.nome)}</h2><button class="btn sm" id="dx">Fechar</button></div>
    <div class="fgrid">
      <label class="fld"><span>Nome</span><input type="text" id="d_nome" value="${esc(D.nome)}" placeholder="Facial entrada"></label>
      <label class="fld"><span>Endereço (IP)</span><input type="text" id="d_host" value="${esc(D.host)}" placeholder="http://192.168.1.201"></label>
      <label class="fld"><span>Usuário</span><input type="text" id="d_login" value="${esc(D.login)}"></label>
      <label class="fld"><span>Senha</span><input type="password" id="d_pw" value="${esc(D.password)}" autocomplete="new-password"></label>
      <label class="fld"><span>Sentido</span><select id="d_sent"><option value="entrada" ${D.sentido==="entrada"?"selected":""}>Entrada (avisa "chegou")</option><option value="saida" ${D.sentido==="saida"?"selected":""}>Saída (avisa "saiu")</option></select></label>
      <label class="fld"><span>Câmera que confirma a passagem</span><select id="d_cam"><option value="">Nenhuma (só o terminal)</option>${cams.map(c=>`<option value="${esc(c.id)}" ${D.camera_portao===c.id?"selected":""}>${esc(c.nome)}${(c.analytics.linha||{}).on?"":" (sem linha ativa)"}</option>`).join("")}</select><small>A câmera precisa do analítico "Contagem de passagem" com a linha desenhada.</small></label>
      <label class="fld"><span>Consulta a cada (s)</span><input type="number" id="d_poll" value="${D.poll_s}" min="0.5" step="0.5"></label>
      <label class="fld"><span>device_id do terminal (opcional)</span><input type="text" id="d_did" value="${esc(D.device_id||"")}"><small>Só para o modo Monitor com vários terminais.</small></label>
    </div>
    <div class="btns"><label class="switch"><input type="checkbox" id="d_en" ${D.enabled?"checked":""}> Terminal ativo</label><button class="btn sm" id="dtest" type="button">Testar conexão</button><span id="dres" class="muted" role="status"></span></div>
    <p class="err" id="derr" role="alert"></p>
    <div class="btns" style="justify-content:flex-end"><button class="btn" id="dcancel">Cancelar</button><button class="btn pri" id="dsave">${isNew?"Cadastrar terminal":"Salvar"}</button></div>`, "sm");
  const val = () => ({nome:$("#d_nome",box).value.trim(), host:$("#d_host",box).value.trim(), login:$("#d_login",box).value, password:$("#d_pw",box).value,
    sentido:$("#d_sent",box).value, camera_portao:$("#d_cam",box).value || null, poll_s:+$("#d_poll",box).value, enabled:$("#d_en",box).checked, device_id:$("#d_did",box).value.trim()});
  $("#dx",box).onclick = closeModal; $("#dcancel",box).onclick = closeModal;
  $("#dtest",box).onclick = async () => { const r = $("#dres",box); r.textContent = "Testando…"; r.className = "muted";
    const t = await api("/api/devices/test", {method:"POST", body:{...val(), id: dev && dev.id}});
    if (t.ok) { r.textContent = `Conectado, ${t.registros_24h} acessos nas últimas 24 h`; r.className = "okmsg"; } else { r.textContent = "Falhou: " + t.erro; r.className = "err"; } };
  $("#dsave",box).onclick = async () => { const b = val(); if (!b.nome || !b.host) { $("#derr",box).textContent = "Preencha nome e endereço."; return; }
    try { if (isNew) await api("/api/devices", {method:"POST", body:b}); else await api(`/api/devices/${dev.id}`, {method:"PUT", body:b});
      closeModal(); toast("Terminal salvo."); PAGES.terminais.refresh(); } catch (e) { $("#derr",box).textContent = e.message; } };
}

/* ================= ALUNOS ================= */
PAGES.alunos = {
  async mount(el) {
    el.innerHTML = header("Alunos e responsáveis", "O ID de cada aluno precisa ser igual ao cadastrado no terminal facial",
      `<button class="btn" id="impB">Importar CSV</button><a class="btn" href="/api/students/export.csv">Exportar CSV</a><button class="btn pri" id="novoA">+ Novo aluno</button>`) + `
      <section class="card" style="display:flex;flex-direction:column;gap:12px"><div class="sp"><input type="text" id="busca" placeholder="Buscar por nome, turma, responsável ou ID" style="flex:1" aria-label="Buscar aluno"><span class="muted" id="cnt"></span></div>
      <div class="scroll"><table><thead><tr><th>ID terminal</th><th>Aluno</th><th>Turma</th><th>Responsáveis</th><th>WhatsApp</th><th>Telegram</th><th>Facial</th><th>Ativo</th><th></th></tr></thead><tbody id="stb"></tbody></table></div></section>
      <input type="file" id="csvf" accept=".csv,text/csv" class="hide">`;
    $("#novoA").onclick = () => studentForm(null);
    $("#impB").onclick = () => $("#csvf").click();
    $("#csvf").onchange = async e => { const f = e.target.files[0]; if (!f) return; const r = await api("/api/students/import", {method:"POST", body:{csv: await f.text()}}); toast(`${r.importados} aluno(s) importado(s).`); e.target.value = ""; this.refresh(); };
    $("#busca").oninput = () => this.render();
    await this.refresh();
  },
  async refresh() { this.rows = await api("/api/students"); this.render(); },
  render() {
    const q = $("#busca").value.toLowerCase(), L = this.rows.filter(s => !q || [s.user_id,s.nome,s.turma,s.responsavel,s.responsavel2].join(" ").toLowerCase().includes(q));
    $("#cnt").textContent = `${L.length} de ${this.rows.length}`;
    $("#stb").innerHTML = L.map(s => `<tr><td>${esc(s.user_id)}</td><td><b>${esc(s.nome)}</b></td><td>${esc(s.turma)}</td><td>${esc(s.responsavel)}${s.responsavel2?"<br>"+esc(s.responsavel2):""}</td>
      <td>${s.telefone?esc(s.telefone):'<span class="pill bad">sem telefone</span>'}${s.telefone2?"<br>"+esc(s.telefone2):""}</td>
      <td><span class="pill ${s.telegram_vinculados?"ok":"off"}">${s.telegram_vinculados} de 2</span></td>
      <td><span class="pill ${s.consentimento_facial?"ok":"off"}">${s.consentimento_facial?"consentido":"não (cartão)"}</span></td><td>${(s.ativo??1)?"sim":"não"}</td>
      <td class="btns" style="justify-content:flex-end"><button class="btn sm" data-ed="${esc(s.user_id)}">Editar</button><button class="btn sm danger" data-del="${esc(s.user_id)}">Remover</button></td></tr>`).join("")
      || '<tr><td colspan="9" class="muted">Nenhum aluno.</td></tr>';
    $$("#stb [data-ed]").forEach(b => b.onclick = () => studentForm(this.rows.find(s => s.user_id === b.dataset.ed)));
    $$("#stb [data-del]").forEach(b => b.onclick = async () => { if (!confirm("Remover este aluno?")) return; await api(`/api/students/${encodeURIComponent(b.dataset.del)}`, {method:"DELETE"}); this.refresh(); });
  }
};
function studentForm(s) {
  const isNew = !s, D = s || {user_id:"", nome:"", turma:"", responsavel:"", telefone:"", responsavel2:"", telefone2:"", consentimento_facial:0, ativo:1};
  const f = (k, l, t="text", ph="") => `<label class="fld"><span>${l}</span><input type="${t}" id="s_${k}" value="${esc(D[k]||"")}" placeholder="${ph}" ${k==="user_id"&&!isNew?"readonly":""}></label>`;
  const box = openModal(`<div class="sp"><h2 style="font-size:20px">${isNew?"Novo aluno":"Editar aluno"}</h2><button class="btn sm" id="sx">Fechar</button></div>
    <div class="fgrid">${f("user_id","ID no terminal facial","text","1001")}${f("nome","Nome completo")}${f("turma","Turma","text","7º B")}
      ${f("responsavel","Responsável 1")}${f("telefone","WhatsApp do responsável 1","tel","11999990000")}${f("responsavel2","Responsável 2 (opcional)")}${f("telefone2","WhatsApp do responsável 2","tel")}</div>
    <div class="btns"><label class="switch"><input type="checkbox" id="s_cf" ${D.consentimento_facial?"checked":""}> Responsável consentiu o reconhecimento facial</label>
      <label class="switch"><input type="checkbox" id="s_at" ${(D.ativo??1)?"checked":""}> Aluno ativo</label></div>
    <p class="muted" style="margin:0">Sem consentimento, cadastre só o cartão no terminal: o aviso de entrada e saída funciona igual.</p>
    ${isNew ? "" : `<div class="sec"><h3>Telegram dos responsáveis</h3>
      <p class="muted" style="margin:0">${D.telegram_vinculados} de 2 responsáveis vinculados. Envie este link aos responsáveis: ao abrir e tocar em Iniciar, eles passam a receber os avisos.</p>
      ${D.link_telegram ? `<div class="btns"><input type="text" readonly value="${esc(D.link_telegram)}" style="flex:1" aria-label="Link do Telegram"><button class="btn sm" id="s_copy" type="button">Copiar link</button></div>`
        : `<p class="err" style="margin:0">Configure o bot do Telegram em Mensageria para gerar o link.</p>`}
      <div class="btns"><button class="btn sm" id="s_new" type="button">Gerar novo link (invalida o anterior)</button><button class="btn sm danger" id="s_unl" type="button">Desvincular Telegram</button></div></div>`}
    <p class="err" id="serr" role="alert"></p>
    <div class="btns" style="justify-content:flex-end"><button class="btn" id="scancel">Cancelar</button><button class="btn pri" id="ssave">Salvar</button></div>`, "sm");
  $("#sx",box).onclick = closeModal; $("#scancel",box).onclick = closeModal;
  const tg = async acao => { await api(`/api/students/${encodeURIComponent(D.user_id)}/telegram`, {method:"POST", body:{acao}}); await PAGES.alunos.refresh(); closeModal(); studentForm(PAGES.alunos.rows.find(x=>x.user_id===D.user_id)); toast(acao==="novo_codigo"?"Novo link gerado.":"Telegram desvinculado."); };
  if ($("#s_copy",box)) $("#s_copy",box).onclick = async () => { try { await navigator.clipboard.writeText(D.link_telegram); toast("Link copiado."); } catch { $("input[readonly]",box).select(); } };
  if ($("#s_new",box)) $("#s_new",box).onclick = () => tg("novo_codigo");
  if ($("#s_unl",box)) $("#s_unl",box).onclick = () => { if (confirm("Remover os responsáveis vinculados no Telegram?")) tg("desvincular"); };
  $("#ssave",box).onclick = async () => { const b = {}; for (const k of ["user_id","nome","turma","responsavel","telefone","responsavel2","telefone2"]) b[k] = $("#s_"+k,box).value.trim();
    b.consentimento_facial = $("#s_cf",box).checked; b.ativo = $("#s_at",box).checked ? 1 : 0;
    try { await api("/api/students", {method:"POST", body:b}); closeModal(); toast("Aluno salvo."); PAGES.alunos.refresh(); } catch (e) { $("#serr",box).textContent = e.message; } };
}

/* ================= IA (protegida por senha) ================= */
PAGES.ia = {
  async mount(el) {
    const st = await api("/api/ia/status");
    if (!st.desbloqueada) return this.lock(el, st);
    let c, asr;
    try { [c, asr] = await Promise.all([api("/api/settings/ia"), api("/api/settings/asr")]); }
    catch (e) { return this.lock(el, st); }
    const cams = await api("/api/cameras");
    const counts = {off:0, auto:0, manual:0};
    cams.forEach(cm => Object.entries(cm.analytics||{}).forEach(([k,v]) => { if (v.on && !(CAT.analytics.find(a=>a.id===k)||{}).sem_alerta) counts[v.vlm] = (counts[v.vlm]||0)+1; }));
    el.innerHTML = voltar() + header("Inteligência artificial", "Etapa 2: a IA confirma ou descarta o que a heurística disparou, em vídeo e em áudio",
      `<span class="chip fill">Área desbloqueada por 30 min</span><button class="btn sm" id="i_lock">Bloquear agora</button>`)
      + (st.senha_padrao ? `<div class="banner">A senha desta área ainda é a inicial. Troque no fim da página.</div>` : "") + `
      <section class="card form"><div class="sp"><h2>Conexão</h2><label class="switch"><input type="checkbox" id="i_on" ${c.habilitada?"checked":""}> IA habilitada</label></div>
        <div class="fgrid">
          <label class="fld"><span>Provedor</span><select id="i_prov"><option value="nuvem" ${c.provedor!=="local"?"selected":""}>Nuvem (padrão)</option><option value="local" ${c.provedor==="local"?"selected":""}>Servidor local compatível</option></select></label>
          <label class="fld"><span>Chave da API</span><input type="password" id="i_key" value="${esc(c.api_key)}" placeholder="cole a chave da API" autocomplete="off"></label>
          <label class="fld"><span>Quadros enviados por alerta</span><input type="number" id="i_q" min="2" max="8" value="${c.quadros}"></label>
          <label class="fld"><span>Segundos de áudio por alerta</span><input type="number" id="i_s" min="5" max="60" value="${c.segundos_audio}"></label>
          <label class="fld"><span>Máximo de análises por minuto</span><input type="number" id="i_max" min="1" value="${c.max_por_minuto}"><small>Controla o custo da API.</small></label>
          <label class="fld"><span>Tempo limite (s)</span><input type="number" id="i_to" min="10" value="${c.timeout_s}"></label>
        </div>
        <label class="switch"><input type="checkbox" id="i_omni" ${c.usar_omni_na_fusao?"checked":""}> Quando vídeo e áudio dispararem juntos, analisar os dois no mesmo pedido</label>
        <label class="switch"><input type="checkbox" id="i_mos" ${c.mosaico!==false?"checked":""}> Enviar os quadros como um mosaico numa única imagem (recomendado)</label>
        <details><summary>Avançado: endereço e modelos (deixe em branco para usar o padrão)</summary><div class="fgrid" style="margin-top:12px">
          <label class="fld" style="grid-column:span 2"><span>Endereço da API</span><input type="text" id="i_url" value="${esc(c.base_url)}" placeholder="padrão"></label>
          <label class="fld"><span>Modelo de vídeo</span><input type="text" id="i_mv" value="${esc(c.modelo_video)}" placeholder="padrão"></label>
          <label class="fld"><span>Modelo de áudio</span><input type="text" id="i_ma" value="${esc(c.modelo_audio)}" placeholder="padrão"></label>
          <label class="fld"><span>Modelo vídeo + áudio</span><input type="text" id="i_mo" value="${esc(c.modelo_omni)}" placeholder="padrão"></label></div></details>
        <div class="btns"><button class="btn pri" id="i_sv">Salvar</button><button class="btn" id="i_ts">Testar conexão</button><button class="btn sm" id="i_def" type="button">Restaurar padrões</button></div>
        <div id="i_res"></div></section>
      <section class="card form"><h2>Modo da IA nos analíticos</h2>
        <p class="muted" style="margin:0">Hoje, nos analíticos ativos: <b>${counts.auto||0}</b> automáticos, <b>${counts.manual||0}</b> manuais e <b>${counts.off||0}</b> desligados. Ajuste cada um em Câmeras e analíticos, ou aplique a todos:</p>
        <div class="btns"><button class="btn" data-all="auto">Automática em todos</button><button class="btn" data-all="manual">Manual em todos</button><button class="btn" data-all="off">Desligada em todos</button><button class="btn" data-all="padrao">Voltar ao recomendado</button></div></section>
      <section class="card form"><h2>Transcrição local (opcional)</h2>
        <p class="muted" style="margin:0">Transcreve no próprio computador para achar palavras-gatilho (etapa 1 de agressão verbal). Requer <code>pip install faster-whisper</code>. Sem ela, a etapa 1 usa o tom de voz e a IA de áudio transcreve o trecho do alerta.</p>
        <label class="switch"><input type="checkbox" id="a_on" ${asr.habilitada?"checked":""}> Transcrição local ligada</label>
        <div class="fgrid"><label class="fld"><span>Modelo</span><select id="a_mod">${[["base","base (leve, erra mais)"],["small","small (recomendado)"],["medium","medium (acerta mais, pesado: 1 ou 2 salas)"],["large-v3-turbo","large-v3-turbo (o melhor, só 1 sala no M1)"]].map(([v,l])=>`<option value="${v}" ${(asr.modelo||"small")===v?"selected":""}>${l}</option>`).join("")}</select></label>
          <label class="fld"><span>Tolerância a erros de escuta</span><select id="a_tol">${[["1","Só a frase exata"],["0.88","Pouca"],["0.82","Média (recomendado)"],["0.75","Alta (mais falso alarme)"]].map(([v,l])=>`<option value="${v}" ${String(asr.tolerancia??0.82)===v?"selected":""}>${l}</option>`).join("")}</select><small>Aceita a frase ouvida com pequenos erros, como "vo te pega" para "vou te pegar".</small></label>
          <label class="fld"><span>Precisão da busca</span><select id="a_beam">${[["1","Rápida"],["5","Cuidadosa (recomendado)"]].map(([v,l])=>`<option value="${v}" ${String(asr.beam??5)===v?"selected":""}>${l}</option>`).join("")}</select></label>
          <label class="switch" style="grid-column:1/-1"><input type="checkbox" id="a_limp" ${asr.limpar_audio!==false?"checked":""}> Limpar o áudio antes de transcrever (tira zumbido e ruído de fundo, nivela a voz)</label>
          <label class="fld" style="grid-column:span 2"><span>Palavras-gatilho (uma por linha)</span><textarea id="a_gat">${esc((asr.gatilhos||[]).join("\n"))}</textarea></label></div>
        <div class="btns"><button class="btn pri" id="a_sv">Salvar transcrição</button></div></section>
      <section class="card form"><h2>Senha desta área</h2><div class="fgrid">
        <label class="fld"><span>Senha atual da IA</span><input type="password" id="ip_at" autocomplete="off"></label>
        <label class="fld"><span>Nova senha da IA (mín. 6)</span><input type="password" id="ip_nv" autocomplete="new-password"></label></div>
        <div class="btns"><button class="btn pri" id="ip_sv">Trocar senha da IA</button><span id="ip_res" class="err" role="status"></span></div></section>`;
    $("#i_lock").onclick = async () => { await api("/api/ia/bloquear", {method:"POST"}); toast("Área de IA bloqueada."); go(); };
    $("#i_def").onclick = () => { $("#i_prov").value = "nuvem"; for (const id of ["#i_url","#i_mv","#i_ma","#i_mo"]) $(id).value = ""; };
    const save = async () => api("/api/settings/ia", {method:"PUT", body:{habilitada:$("#i_on").checked, provedor:$("#i_prov").value, base_url:$("#i_url").value.trim(), api_key:$("#i_key").value.trim(),
      modelo_video:$("#i_mv").value.trim(), modelo_audio:$("#i_ma").value.trim(), modelo_omni:$("#i_mo").value.trim(), quadros:+$("#i_q").value, segundos_audio:+$("#i_s").value,
      max_por_minuto:+$("#i_max").value, timeout_s:+$("#i_to").value, usar_omni_na_fusao:$("#i_omni").checked, mosaico:$("#i_mos").checked}});
    $("#i_sv").onclick = async () => { const r = await save(); $("#i_key").value = r.api_key; toast("Configuração da IA salva."); loadKpis(); };
    $("#i_ts").onclick = async () => { await save(); $("#i_res").innerHTML = '<p class="muted">Testando a chave e enviando imagem e áudio de teste às três IAs…</p>';
      const res = await api("/api/settings/ia/test", {method:"POST"});
      $("#i_res").innerHTML = `<table><thead><tr><th>Uso</th><th>Resultado</th></tr></thead><tbody>${res.map(r=>`<tr><td>${esc(r.uso)}</td><td>${r.ok?`<span class="pill ok">OK em ${r.ms} ms</span>${r.resposta?` <span class="muted">"${esc(r.resposta)}"</span>`:""}`:`<span class="pill bad">falhou</span> <span class="muted">${esc(r.erro)}</span>`}</td></tr>`).join("")}</tbody></table>`; };
    $$("[data-all]").forEach(b => b.onclick = async () => { if (!confirm("Aplicar a todos os analíticos de todas as câmeras?")) return;
      for (const cm of cams) { for (const [k,v] of Object.entries(cm.analytics||{})) { const a = CAT.analytics.find(x=>x.id===k); if (a) v.vlm = b.dataset.all === "padrao" ? a.vlm_padrao : b.dataset.all; }
        await api(`/api/cameras/${cm.id}`, {method:"PUT", body:{analytics:cm.analytics}}); }
      toast("Modo da IA aplicado."); go(); });
    $("#a_sv").onclick = async () => { await api("/api/settings/asr", {method:"PUT", body:{habilitada:$("#a_on").checked, modelo:$("#a_mod").value, tolerancia:+$("#a_tol").value, beam:+$("#a_beam").value, limpar_audio:$("#a_limp").checked, gatilhos:$("#a_gat").value.split("\n").map(s=>s.trim()).filter(Boolean)}}); toast("Transcrição salva."); };
    $("#ip_sv").onclick = async () => { try { await api("/api/ia/senha", {method:"POST", body:{atual:$("#ip_at").value, nova:$("#ip_nv").value}}); $("#ip_res").className = "okmsg"; $("#ip_res").textContent = "Senha da IA alterada."; }
      catch (e) { $("#ip_res").className = "err"; $("#ip_res").textContent = e.message; } };
  },
  lock(el, st) {
    el.innerHTML = voltar() + header("Inteligência artificial", "Área protegida por senha própria") + `
      <section class="card form" style="max-width:460px"><h2>Área bloqueada</h2>
        <p class="muted" style="margin:0">Digite a senha da área de Inteligência artificial. Ela é diferente da senha do painel e libera a área por 30 minutos.</p>
        <form id="ia_f" class="form"><label class="fld"><span>Senha da IA</span><input type="password" id="ia_pw" autocomplete="off" required></label>
        <button class="btn pri" type="submit">Desbloquear</button><p class="err" id="ia_err" role="alert"></p></form></section>`;
    $("#ia_pw").focus();
    $("#ia_f").onsubmit = async e => { e.preventDefault();
      try { await api("/api/ia/desbloquear", {method:"POST", body:{senha:$("#ia_pw").value}}); go(); }
      catch (err) { $("#ia_err").textContent = "Senha incorreta."; } };
  }
};

/* ================= MENSAGERIA ================= */
PAGES.mensageria = {
  async mount(el) {
    const [m, w, t, ts] = await Promise.all([api("/api/settings/mensageria"), api("/api/settings/whatsapp"), api("/api/settings/telegram"), api("/api/telegram/status")]);
    const opt = (id, v) => `<select id="${id}">${Object.entries(CANAL).map(([k,l])=>`<option value="${k}" ${v===k?"selected":""}>${l}</option>`).join("")}</select>`;
    el.innerHTML = header("Mensagens", "Avisos de entrada e saída às famílias e alertas à equipe, por WhatsApp e/ou Telegram")
      + (K.modo_sombra ? `<div class="banner sombra"><span><b>Modo sombra ligado:</b> os alertas ficam só no painel e nada é enviado à equipe. O teste de envio funciona, mas os alertas não.</span><button class="btn sm pri" id="m_sombra_off">Desligar e começar a enviar</button></div>` : "")
      + `
      <section class="card form"><h2>Canais</h2><div class="fgrid">
        <label class="fld"><span>Avisos às famílias por</span>${opt("m_fam", m.familias)}</label>
        <label class="fld"><span>Alertas à equipe por</span>${opt("m_eq", m.equipe)}</label>
        <label class="fld"><span>Severidade mínima para a equipe</span><select id="m_sev">${["baixa","media","alta","critica"].map(s=>`<option value="${s}" ${m.severidade_minima_equipe===s?"selected":""}>${SEV[s]}</option>`).join("")}</select></label>
        <label class="fld"><span>Quando avisar a equipe (analíticos com IA automática)</span><select id="m_quando"><option value="na_hora" ${(m.equipe_quando||"na_hora")==="na_hora"?"selected":""}>Na hora; a IA completa a mensagem depois</option><option value="apos_ia" ${m.equipe_quando==="apos_ia"?"selected":""}>Só depois que a IA confirmar</option></select>
          <small>No Telegram, a equipe recebe o vídeo do evento, a causa e os botões Confirmar, Falso alerta e Encaminhar.</small></label></div>
        <div class="btns"><label class="switch"><input type="checkbox" id="m_ae" ${m.avisar_entrada?"checked":""}> Avisar quando o aluno entra</label><label class="switch"><input type="checkbox" id="m_as" ${m.avisar_saida?"checked":""}> Avisar quando o aluno sai</label></div>
        <p class="muted" style="margin:0">Alertas à equipe só saem com o modo sombra desligado (Sistema). Com a IA automática, saem depois que a IA confirma. Nunca levam imagem nem nome de aluno.</p>
        <div class="btns"><button class="btn pri" id="m_sv">Salvar canais</button></div></section>

      <section class="card form"><div class="sp"><h2>Telegram</h2><span class="pill ${ts.estado==="online"?"ok":ts.estado==="erro"?"bad":"off"}">${ts.estado==="online" ? "bot online" + (ts.bot ? ", @" + esc(ts.bot) : "") : ts.estado==="erro" ? "erro: " + esc(ts.erro) : "desligado"}</span></div>
        <p class="muted" style="margin:0;line-height:1.6">1) No Telegram, fale com <b>@BotFather</b>, envie <code>/newbot</code> e copie o token. 2) Cole abaixo, ligue e salve. 3) Em Alunos, cada aluno tem um link próprio para os responsáveis tocarem em Iniciar. Não precisa de IP público.</p>
        <div class="fgrid"><label class="fld"><span>Token do bot</span><input type="password" id="t_tok" value="${esc(t.token)}" autocomplete="off" placeholder="123456:ABC..."></label></div>
        <label class="switch"><input type="checkbox" id="t_on" ${t.habilitado?"checked":""}> Telegram ligado</label>
        <div class="btns"><button class="btn pri" id="t_sv">Salvar Telegram</button><button class="btn" id="t_ts">Testar e enviar para a equipe</button><span id="t_res" class="muted" role="status"></span></div>
        <div class="sec"><h3>Equipe no Telegram (${ts.equipe})</h3>
          ${ts.link_equipe ? `<p class="muted" style="margin:0">Cada pessoa da equipe abre este link e toca em Iniciar. Também funciona em grupo: adicione o bot ao grupo e envie o comando do link.</p>
          <div class="btns"><input type="text" readonly value="${esc(ts.link_equipe)}" style="flex:1" aria-label="Link da equipe"><button class="btn sm" id="t_copy" type="button">Copiar link</button></div>` : `<p class="muted" style="margin:0">O link da equipe aparece depois que o bot estiver online.</p>`}
          ${(t.equipe_chat_ids||[]).length ? `<table><thead><tr><th>Chat</th><th></th></tr></thead><tbody>${t.equipe_chat_ids.map(c=>`<tr><td>${esc(c)}</td><td style="text-align:right"><button class="btn sm danger" data-rm="${esc(c)}">Remover</button></td></tr>`).join("")}</tbody></table>` : ""}
          <p class="muted" style="margin:0">Famílias vinculadas: ${ts.familias} aluno(s) com responsável no Telegram.</p></div></section>

      <section class="card form"><h2>WhatsApp</h2><div class="fgrid">
        <label class="fld"><span>Modo</span><select id="w_modo"><option value="dry_run" ${w.modo!=="cloud"?"selected":""}>Simulado (registra, não envia)</option><option value="cloud" ${w.modo==="cloud"?"selected":""}>API oficial (Meta Cloud API)</option></select></label>
        <label class="fld"><span>Token de acesso</span><input type="password" id="w_tok" value="${esc(w.token)}" autocomplete="off"></label>
        <label class="fld"><span>Phone number ID</span><input type="text" id="w_pid" value="${esc(w.phone_number_id)}"></label>
        <label class="fld"><span>Versão da API</span><input type="text" id="w_ver" value="${esc(w.api_version)}"></label>
        <label class="fld"><span>Idioma dos modelos</span><input type="text" id="w_lang" value="${esc(w.idioma)}"></label>
        <label class="fld"><span>Token de verificação do webhook</span><input type="text" id="w_vt" value="${esc(w.verify_token)}"><small>Webhook: ${esc(location.origin)}/api/whatsapp/webhook</small></label>
        <label class="fld"><span>Modelo de entrada</span><input type="text" id="w_te" value="${esc(w.template_entrada)}"><small>"Olá! Informamos que {{1}} chegou à escola às {{2}}."</small></label>
        <label class="fld"><span>Modelo de saída</span><input type="text" id="w_ts" value="${esc(w.template_saida)}"><small>"Olá! Informamos que {{1}} saiu da escola às {{2}}."</small></label>
        <label class="fld"><span>Modelo para a equipe</span><input type="text" id="w_teq" value="${esc(w.template_equipe)}"><small>4 parâmetros: severidade, local, hora, tipo.</small></label>
        <label class="fld" style="grid-column:span 2"><span>Telefones da equipe (um por linha)</span><textarea id="w_eq">${esc((w.equipe||[]).join("\n"))}</textarea></label></div>
        <div class="btns"><button class="btn pri" id="w_sv">Salvar WhatsApp</button><input type="tel" id="w_tel" placeholder="Telefone para teste" aria-label="Telefone para teste"><button class="btn" id="w_test">Enviar teste</button><span id="w_res" class="muted" role="status"></span></div></section>`;
    const so = $("#m_sombra_off");
    if (so) so.onclick = async () => { await api("/api/settings/geral", {method:"PUT", body:{modo_sombra:false}}); toast("Modo sombra desligado: os próximos alertas vão para a equipe."); await loadKpis(); this.mount(el); };
    $("#m_sv").onclick = async () => { await api("/api/settings/mensageria", {method:"PUT", body:{familias:$("#m_fam").value, equipe:$("#m_eq").value, severidade_minima_equipe:$("#m_sev").value, equipe_quando:$("#m_quando").value, avisar_entrada:$("#m_ae").checked, avisar_saida:$("#m_as").checked}}); toast("Canais salvos."); loadKpis(); };
    const saveT = () => api("/api/settings/telegram", {method:"PUT", body:{token:$("#t_tok").value.trim(), habilitado:$("#t_on").checked}});
    $("#t_sv").onclick = async () => { await saveT(); toast("Telegram salvo. O bot conecta em alguns segundos."); setTimeout(go, 4000); };
    $("#t_ts").onclick = async () => { await saveT(); const r = await api("/api/telegram/test", {method:"POST", body:{}}); $("#t_res").textContent = r.ok ? `Bot @${r.bot} ok, ${r.enviados} mensagem(ns) de teste enviada(s)` : r.erro; $("#t_res").className = r.ok ? "okmsg" : "err"; };
    if ($("#t_copy")) $("#t_copy").onclick = async () => { try { await navigator.clipboard.writeText(ts.link_equipe); toast("Link copiado."); } catch {} };
    $$("[data-rm]").forEach(b => b.onclick = async () => { await api("/api/telegram/equipe/remover", {method:"POST", body:{chat_id:b.dataset.rm}}); go(); });
    const saveW = () => api("/api/settings/whatsapp", {method:"PUT", body:{modo:$("#w_modo").value, token:$("#w_tok").value.trim(), phone_number_id:$("#w_pid").value.trim(), api_version:$("#w_ver").value.trim(),
      idioma:$("#w_lang").value.trim(), verify_token:$("#w_vt").value.trim(), template_entrada:$("#w_te").value.trim(), template_saida:$("#w_ts").value.trim(), template_equipe:$("#w_teq").value.trim(),
      equipe:$("#w_eq").value.split("\n").map(s=>s.trim()).filter(Boolean)}});
    $("#w_sv").onclick = async () => { await saveW(); toast("WhatsApp salvo."); loadKpis(); };
    $("#w_test").onclick = async () => { await saveW(); const r = await api("/api/settings/whatsapp/test", {method:"POST", body:{telefone:$("#w_tel").value}}); $("#w_res").textContent = `${r.status}: ${r.detalhe}`; };
  }
};

/* ================= SISTEMA ================= */
const voltar = () => `<a class="voltar" href="#geral"><svg width="9" height="14" viewBox="0 0 9 14" aria-hidden="true"><path d="M7.5 1.5 2 7l5.5 5.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>Sistema</a>`;
const cadeado = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>';

PAGES.geral = {
  async mount(el) {
    const [g, m, au] = await Promise.all([api("/api/settings/geral"), api("/api/settings/motor"), api("/api/audit?limit=100")]);
    el.innerHTML = header("Sistema", "Escola, privacidade, desempenho, senha e registro de atividades") + `
      <section class="card form"><h2>Identidade da escola</h2>
        <div class="ident">
          <div class="ident-prev">${K.logo_v ? `<img src="/api/logo?v=${K.logo_v}" alt="Logo atual da escola">` : `<span class="muted">Sem logo</span>`}</div>
          <div class="ident-txt"><p class="muted" style="margin:0">A logo aparece no menu lateral e na tela de entrada. Use PNG com fundo transparente, de preferência quadrada.</p>
            <div class="btns"><label class="btn"><input type="file" id="lg_f" accept="image/png,image/jpeg,image/webp" class="vh">${K.logo_v ? "Trocar logo" : "Enviar logo"}</label>
            ${K.logo_v ? `<button class="btn ghost danger" id="lg_rm">Remover</button>` : ""}<span class="err" id="lg_err" role="status"></span></div></div>
        </div></section>
      <a class="linha-ajuste" href="#ia">
        <span class="la-ic"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l1.9 4.6L18.5 9l-4.6 1.9L12 15.5l-1.9-4.6L5.5 9l4.6-1.4z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/></svg></span>
        <span class="la-t"><b>Inteligência artificial</b><small>Conexão, modelos e modo de análise de cada analítico</small></span>
        <span class="la-lock">${cadeado}Senha própria</span>
        <svg class="la-seta" width="8" height="13" viewBox="0 0 8 13" aria-hidden="true"><path d="M1.5 1.5 6.5 6.5l-5 5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </a>
      <section class="card form"><h2>Escola e privacidade</h2><div class="fgrid">
        <label class="fld"><span>Nome da escola</span><input type="text" id="g_nome" value="${esc(g.escola)}"></label>
        <label class="fld"><span>Guardar quadros e áudio dos alertas por (horas)</span><input type="number" id="g_ret" min="1" value="${g.retencao_horas}"></label></div>
        <label class="switch"><input type="checkbox" id="g_sombra" ${g.modo_sombra?"checked":""}> Modo sombra: alertas só no painel, nada é enviado à equipe (recomendado no início do piloto)</label>
        <div class="sec"><h3>Vídeo dos eventos</h3>
        <label class="switch"><input type="checkbox" id="g_vid" ${g.salvar_video?"checked":""}> Salvar o vídeo de cada alerta (MP4 com áudio, quando houver)</label>
        <div class="fgrid">
          <label class="fld"><span>Segundos antes do evento</span><input type="number" id="g_pre" min="2" max="20" value="${g.video_pre_s}"></label>
          <label class="fld"><span>Segundos depois do evento</span><input type="number" id="g_pos" min="2" max="20" value="${g.video_pos_s}"></label>
          <label class="fld"><span>Quadros por segundo do vídeo</span><select id="g_vfps">${[5,8,10,12,15].map(v=>`<option ${+g.video_fps===v?"selected":""}>${v}</option>`).join("")}</select></label>
          <label class="fld"><span>Largura do vídeo (px)</span><select id="g_vw">${[480,640,960,1280].map(v=>`<option ${+g.video_largura===v?"selected":""}>${v}</option>`).join("")}</select><small>Maior = mais nítido e mais memória.</small></label></div>
        <p class="muted" style="margin:0">Mudanças de quadros por segundo e largura valem para as câmeras reiniciadas (salve a câmera ou reinicie o sistema). Os vídeos seguem a mesma retenção.</p></div>
        <div class="btns"><button class="btn pri" id="g_sv">Salvar</button></div></section>
      <section class="card form"><h2>Desempenho da análise</h2><p class="muted" style="margin:0">Trocar modelo ou dispositivo exige reiniciar o sistema. Velocidade atual: ${(K.motor||{}).quadros_s||0} quadros/s em ${esc((K.motor||{}).device)}.</p><div class="fgrid">
        <label class="fld"><span>Dispositivo</span><select id="m_dev">${["auto","mps","cpu","cuda"].map(v=>`<option ${m.device===v?"selected":""}>${v}</option>`).join("")}</select></label>
        <label class="fld"><span>Pessoas e esqueleto (YOLO26 pose)</span><input type="text" id="m_pose" value="${esc(m.modelo_pose)}"></label>
        <label class="fld"><span>Detector de objetos</span><select id="m_det"><option value="rfdetr" ${m.detector_objetos!=="yolo"?"selected":""}>RF-DETR (mais preciso em objetos pequenos)</option><option value="yolo" ${m.detector_objetos==="yolo"?"selected":""}>YOLO26 (mais leve)</option></select>
          <small>Agora: ${esc((K.motor||{}).objetos || "carrega no primeiro uso")}${(K.motor||{}).objetos_erro ? `, <span class="err">${esc(K.motor.objetos_erro)}</span>` : ""}</small></label>
        <label class="fld"><span>Tamanho do RF-DETR</span><select id="m_rfs">${[["nano","Nano (rápido)"],["small","Small (recomendado no M1)"],["medium","Medium (mais preciso)"],["large","Large (pesado)"]].map(([v,l])=>`<option value="${v}" ${(m.rfdetr_tamanho||"small")===v?"selected":""}>${l}</option>`).join("")}</select></label>
        <label class="fld"><span>Modelo YOLO de objetos</span><input type="text" id="m_obj" value="${esc(m.modelo_objetos)}"><small>Usado quando o detector é YOLO ou se o RF-DETR não estiver instalado.</small></label>
        <label class="fld"><span>Confiança mínima de objeto</span><input type="number" step="0.05" min="0.1" max="0.9" id="m_cobj" value="${m.conf_objetos ?? 0.3}"></label>
        <label class="fld" style="grid-column:span 2"><span>Modelo RF-DETR treinado (opcional)</span><input type="text" id="m_rfw" value="${esc(m.rfdetr_pesos||"")}" placeholder="/Users/voce/modelos/escola_rfdetr.pth">
          <small>Deixe vazio para usar o modelo pronto (celular, faca, tesoura, taco). Para vape e cigarro, treine com fotos da escola e informe o arquivo.</small></label>
        <label class="fld" style="grid-column:span 2"><span>Classes do modelo treinado, na ordem do treino</span><input type="text" id="m_rfc" value="${esc(m.rfdetr_classes||"")}" placeholder="celular,faca,tesoura,taco,vape,cigarro">
          <small>Nomes reconhecidos: celular, faca, tesoura, taco, vape, cigarro, pessoa. Com vape/cigarro, o analítico "Possível fumo" passa a usar o objeto na mão ou na boca.</small></label>
        <label class="fld"><span>Quadros por lote</span><input type="number" id="m_lote" value="${m.lote}"></label>
        <label class="fld"><span>Confiança mínima de pessoa</span><input type="number" step="0.05" id="m_conf" value="${m.conf}"></label>
        <label class="fld"><span>Câmera offline após (s)</span><input type="number" id="m_off" value="${m.offline_s}"></label></div>
        <label class="switch"><input type="checkbox" id="m_maos" ${m.objetos_nas_maos!==false?"checked":""}> Procurar objetos também em recortes ampliados das mãos (melhor para celular e vape de longe)${(K.motor||{}).recortes_maos!=null ? `, ${K.motor.recortes_maos} recorte(s) no último lote` : ""}</label>
        <div class="btns"><button class="btn pri" id="m_sv">Salvar</button></div></section>
      <section class="card form"><h2>Senha do painel</h2><div class="fgrid">
        <label class="fld"><span>Senha atual</span><input type="password" id="p_at" autocomplete="current-password"></label>
        <label class="fld"><span>Nova senha (mín. 8)</span><input type="password" id="p_nv" autocomplete="new-password"></label></div>
        <div class="btns"><button class="btn pri" id="p_sv">Trocar senha</button><span id="p_res" class="err" role="status"></span></div></section>
      <section class="card"><h2 style="margin-bottom:8px">Registro de atividades</h2><div class="scroll" style="max-height:360px"><table><thead><tr><th>Quando</th><th>Ação</th><th>Detalhe</th></tr></thead>
        <tbody>${au.map(r=>`<tr><td>${dthm(r.ts)}</td><td>${esc(r.acao)}</td><td class="muted">${esc(r.detalhe)}</td></tr>`).join("")}</tbody></table></div></section>`;
    $("#lg_f").onchange = async e => {
      const f = e.target.files[0]; if (!f) return;
      const fd = new FormData(); fd.append("arquivo", f);
      $("#lg_err").textContent = "Enviando...";
      const r = await fetch("/api/logo", {method:"POST", body:fd});
      if (!r.ok) { $("#lg_err").textContent = ((await r.json().catch(()=>({}))).detail) || "Não foi possível enviar a imagem."; return; }
      await loadKpis(); toast("Logo atualizada."); this.mount(el);
    };
    const rm = $("#lg_rm"); if (rm) rm.onclick = async () => { await api("/api/logo", {method:"DELETE"}); await loadKpis(); toast("Logo removida."); this.mount(el); };
    $("#g_sv").onclick = async () => { await api("/api/settings/geral", {method:"PUT", body:{escola:$("#g_nome").value.trim(), retencao_horas:+$("#g_ret").value, modo_sombra:$("#g_sombra").checked,
      salvar_video:$("#g_vid").checked, video_pre_s:+$("#g_pre").value, video_pos_s:+$("#g_pos").value, video_fps:+$("#g_vfps").value, video_largura:+$("#g_vw").value}}); toast("Salvo."); loadKpis(); };
    $("#m_sv").onclick = async () => { await api("/api/settings/motor", {method:"PUT", body:{device:$("#m_dev").value, modelo_pose:$("#m_pose").value.trim(), modelo_objetos:$("#m_obj").value.trim(),
      detector_objetos:$("#m_det").value, rfdetr_tamanho:$("#m_rfs").value, rfdetr_pesos:$("#m_rfw").value.trim(), rfdetr_classes:$("#m_rfc").value.trim(),
      conf_objetos:+$("#m_cobj").value, objetos_nas_maos:$("#m_maos").checked,
      lote:+$("#m_lote").value, conf:+$("#m_conf").value, offline_s:+$("#m_off").value}}); toast("Salvo. O detector de objetos troca sozinho; pose e dispositivo exigem reiniciar."); };
    $("#p_sv").onclick = async () => { try { await api("/api/settings/senha", {method:"POST", body:{atual:$("#p_at").value, nova:$("#p_nv").value}}); $("#p_res").className = "okmsg"; $("#p_res").textContent = "Senha alterada."; loadKpis(); }
      catch (e) { $("#p_res").className = "err"; $("#p_res").textContent = e.message; } };
  }
};

go();
