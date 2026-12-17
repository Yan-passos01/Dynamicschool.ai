(() => {  // avisa o servidor que esta aba está aberta; ao fechar a última aba, o sistema se encerra
  const id = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2) + Date.now());
  let fechando = false;
  const ping = () => fechando ? null : fetch("/api/aba/ping", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({id, oculta: document.hidden}), keepalive: true}).catch(() => {});
  ping(); setInterval(ping, 5000);
  document.addEventListener("visibilitychange", ping);
  addEventListener("pageshow", e => { if (e.persisted) { fechando = false; ping(); } });
  addEventListener("pagehide", () => { fechando = true; try { navigator.sendBeacon("/api/aba/fechar", JSON.stringify({id})); } catch (e) {} });
})();
