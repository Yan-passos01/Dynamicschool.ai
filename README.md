# dynamicschool.ai

Segurança escolar com câmeras RTSP, áudio das salas, terminais faciais Control iD e avisos por WhatsApp e Telegram.
Todo analítico funciona em duas etapas:
- **Etapa 1, heurística:** sempre ligada, roda local e é rápida.
- **Etapa 2, IA:** analisa vídeo e áudio. Em cada câmera e analítico você escolhe se ela fica **Desligada**, **Automática** ou **Manual**.

## Instalar e rodar (Mac, sem Docker)

```bash
brew install ffmpeg && ./iniciar.sh
```

O `iniciar.sh` cria o ambiente na primeira vez, instala o que faltar, impede o Mac de dormir e abre o navegador. Se a porta 8000 estiver ocupada por outro programa, o painel abre na próxima porta livre (o endereço aparece no terminal).

Abra `http://localhost:8000` (ou `http://IP_DO_MAC:8000` na rede da escola).

| Senha | Inicial | Onde trocar |
|---|---|---|
| Painel | `mvpepic` | Sistema |
| Área de Inteligência artificial | `epic-ia` | dentro da própria área |

As duas senhas iniciais ficam no `config.yaml`. A área de IA é bloqueada por uma senha separada e se tranca de novo após 30 minutos.

## Primeiro acesso, na ordem

1. **Cadastros › Câmeras e analíticos**
   - Revise as câmeras, use **Testar conexão**, desenhe a linha do portão e as zonas.
   - Ligue os analíticos e escolha o modo da IA de cada um.
2. **Cadastros › Terminais faciais**
   - Cadastre os 2 Control iD, com o sentido (entrada ou saída) e a câmera de confirmação.
3. **Configurações › Mensageria**
   - Escolha o canal das famílias e o da equipe: WhatsApp, Telegram ou os dois.
   - Para usar o Telegram, cole o token do bot.
4. **Cadastros › Alunos e responsáveis**
   - Importe o CSV. Exporte de volta para pegar o **link do Telegram** de cada aluno e envie aos responsáveis.
5. **Configurações › Inteligência artificial** (senha própria)
   - Cole a chave da API, clique em **Testar conexão** e ligue a IA.
6. **Sistema**
   - Deixe o **modo sombra** ligado no início do piloto.

## Vídeo do evento

- Cada alerta grava um **MP4** com alguns segundos antes e depois do evento (padrão: 8 s antes e 6 s depois). Inclui áudio nas câmeras com áudio autorizado.
- O vídeo toca no próprio alerta e tem um botão **Baixar vídeo**.
- A configuração fica em **Sistema › Vídeo dos eventos**. Os vídeos seguem a mesma retenção das evidências.

## Conectar a IA

1. Em **Inteligência artificial** (senha própria), cole a chave da API e salve.
2. Clique em **Testar conexão**. O teste:
   - confere se a chave vale;
   - confere se os três modelos estão liberados na conta;
   - envia uma imagem e um áudio reais a cada IA.
3. Com os três **OK**, ligue a IA e escolha o modo de cada analítico (Automática ou Manual).

## Telegram

1. No Telegram, fale com **@BotFather**, envie `/newbot` e copie o token.
2. Em **Mensageria › Telegram**, cole o token, ligue e salve. O bot conecta sozinho, sem IP público nem webhook.
3. **Famílias:** cada aluno tem um link próprio e secreto (`https://t.me/<bot>?start=<código>`), que está no cadastro do aluno e no CSV exportado. O responsável abre o link e toca em **Iniciar**. Cabem até 2 responsáveis por aluno. **Gerar novo link** invalida o anterior.
4. **Equipe:** use o link da equipe, que aparece em Mensageria. Também funciona em grupo do Telegram.
5. Quem quiser parar de receber envia `/sair` ao bot.

## Controle de acesso (entrada e saída)

1. O terminal facial reconhece o aluno. Aqui chegam só o ID, o horário e o sentido.
2. A câmera do portão confirma que **uma** pessoa cruzou a linha, no sentido certo.
3. As regras tratam duplicidade, cadastro e divergências: mais pessoas que rostos, ou câmera offline, retêm o aviso para a portaria.
4. O aviso vai pelos canais escolhidos para até 2 responsáveis: "Olá! Informamos que Pedro **chegou à escola** às 07h32" ou "**saiu da escola**".

## Detectores: cada um na sua especialidade

| O quê | Detector | Por quê |
|---|---|---|
| Pessoas + esqueleto (queda, briga, perseguição, cerco, fumo por gesto) | YOLO26 pose | Só ele entrega os 17 pontos do corpo |
| Objetos (celular, faca, tesoura, taco) | RF-DETR Small | Mais preciso em objeto pequeno e parcialmente coberto pela mão |
| Pessoas no portão / contagem / lotação (opcional, por câmera) | RF-DETR | Conta melhor pessoas pequenas e sobrepostas (sem esqueleto) |

- O celular é procurado no quadro inteiro **e** em recortes ampliados em volta dos pulsos de cada pessoa
  (Sistema › Desempenho › "Procurar objetos também em recortes das mãos"). Conta como "celular em uso" quando está perto do pulso.
- O modelo pronto do RF-DETR baixa sozinho no primeiro uso (~100 MB). No Mac M1 roda no `mps`; se alguma operação não existir no `mps`, cai sozinho para CPU.
- Se o RF-DETR não estiver instalado, o sistema usa o YOLO26 para objetos e avisa em Sistema › Desempenho.
- **Vape e cigarro** não existem no modelo pronto. Treine o RF-DETR com fotos da escola (classes `celular,faca,tesoura,taco,vape,cigarro`),
  informe o arquivo `.pth` e a lista de classes em Sistema › Desempenho. A partir daí, "Possível fumo" dispara com o objeto na mão ou na boca.
- Na câmera: "Detector de pessoas" = YOLO26 (padrão) ou RF-DETR (portão/contagem). Com RF-DETR, analíticos de esqueleto não funcionam naquela câmera.

## Analíticos

| Grupo | Analítico | Etapa 1 (heurística) | IA recomendada |
|---|---|---|---|
| Segurança física | Briga / agressão | proximidade + braços rápidos (pose) | Automática |
| | Cerco | várias pessoas ao redor de uma | Automática |
| | Perseguição | duas pessoas rápidas, mesma direção, próximas | Automática |
| | Queda | tronco horizontal após estar em pé | Automática |
| | Objeto perigoso | detector (faca, tesoura, taco) | Automática |
| Áreas e horários | Área restrita · Fora do horário · Sozinho na saída | zonas e horários | Manual |
| | Área reservada · Lotação | zonas e contagem | Desligada |
| | Contagem de passagem | linha do portão | — |
| Convivência | Isolamento · Fumo/vape · Celular em sala | pose e detector | variado |
| Áudio | Gritaria · Agressão verbal | nível sonoro, fala elevada, palavra-gatilho | Manual / Automática |
| Técnicos | câmera offline/congelada, sem áudio, terminal sem comunicação | sempre | — |

**Fusão:** vídeo e áudio na mesma câmera, em até 15 s, viram um alerta **Crítico**, analisado pela IA de vídeo + áudio.

## Testar sem a escola

```bash
python tools/fake_controlid.py --porta 8081 &  python tools/fake_controlid.py --porta 8082 &
python tools/teste_heuristicas.py
python tools/checar_instalacao.py
```

## Privacidade

- Nenhuma biometria é guardada aqui.
- Os quadros e o áudio de cada alerta são apagados após a retenção (72 h por padrão).
- O áudio só é captado nas câmeras autorizadas.
- As mensagens nunca levam imagem. A mensagem à equipe não leva nome de aluno.
- Toda alteração e decisão fica no registro de atividades.
