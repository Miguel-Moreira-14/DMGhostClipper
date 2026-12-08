# DMGhostClipper — Observador em tempo real (PoC local)

**Estado:** protótipo experimental para primeira instalação e teste controlado.

Este módulo é autónomo e não importa a aplicação de produção, não abre a base de dados da aplicação e não altera as pastas da aplicação. Fica em experiments/qwen3vl/realtime_observer/.

## O que faz nesta versão

1. Liga ao OBS Studio através do obs-websocket 5.x em 127.0.0.1:4455.
2. Captura screenshots diretamente da fonte OBS escolhida (recomendado: a fonte de captura do Warzone, normalmente Game Capture).
3. Analisa localmente o HUD com Windows OCR em inglês.
4. Captura a imagem para OCR a 1 imagem por segundo, em 1280×720, para reduzir a carga de captura.
5. Sinais explícitos do HUD (ENEMY DOWNED, ENEMY KILLED, ELIMINATION, DOUBLE KILL, TRIPLE KILL, SQUAD WIPE e VICTORY) recomendam diretamente um clip; o Qwen não pode vetar estes sinais.
6. Só chama o Qwen para candidatos ambíguos, como HEADSHOT sem uma mensagem explícita de evento. Envia-lhe uma imagem reduzida, no máximo 1280×720, e uma resposta curta.
   - O contexto inicial é 4096 tokens. Só é aumentado temporariamente para 8192 se o Ollama devolver explicitamente um erro de limite de contexto.
7. No modo automático, agrupa os eventos aprovados numa única janela: espera 10 segundos sem novos eventos e reinicia a contagem sempre que deteta outro. No fim da janela envia um único pedido ao Aitum Vertical, evitando um ficheiro por cada derrube/kill próxima.
8. Regista cada candidato, a decisão, a origem da decisão, a incerteza e o resultado do pedido de gravação em JSONL.

**Limites importantes desta primeira versão:** a deteção é acionada por texto HUD. Não promete detetar todos os momentos visuais (clutch, jogadas engraçadas ou combates sem texto). O Qwen é conservador, mas pode errar. Os sinais explícitos do HUD são tratados como eventos de clip por regra determinística; enemy_downed nunca é convertido em kill confirmada. O sistema não confirma identidade do alvo nem contagem de kills.

## Qualidade e impacto no jogo

- A imagem enviada à IA é um screenshot separado da fonte OBS. Não altera a imagem apresentada no monitor nem reencoda a gravação do jogo.
- Os screenshots de análise são enviados diretamente do Python para o Windows OCR através de memória (Base64 + stream WinRT), sem criar ficheiros temporários no disco. Os frames dos candidatos enviados ao Qwen são guardados apenas localmente para auditoria.
- Os clips automáticos são pedidos ao Backtrack do Aitum Vertical através do vendor API local do OBS WebSocket, indicando explicitamente a largura e altura da canvas alvo. Vários eventos detetados antes de terminar a janela de 10 segundos sem atividade são agrupados num único pedido/clip; cada novo evento reinicia a contagem. A predefinição é 1080×1920, que é também a resolução por defeito do plugin; altera `aitum.canvas_width` e `aitum.canvas_height` no ficheiro de configuração se a tua canvas usar outra resolução.
- O Aitum responde se aceitou o pedido, mas a API atual não devolve o caminho final nem uma confirmação de conclusão do ficheiro. O observador regista o pedido aceite; confirma o MP4 na pasta definida em Backtrack Recording Path.
- O perfil de baixo impacto limita a captura a 1280×720, qualidade JPEG 78 e 1 screenshot/s. O Qwen recebe no máximo uma imagem reduzida por candidato, contexto até 4096 tokens e resposta curta; só existe um pedido Qwen pendente de cada vez.
- Os três frames originais do candidato continuam guardados localmente para auditoria, sem serem enviados todos ao Qwen.
- Não existem serviços cloud, upload, telemetria, proxy ou fallback externo. O Ollama é fixado em http://127.0.0.1:11434.

## Requisitos

- Windows 11 (Windows OCR / WinRT).
- Python 3.12 x64 e Python Launcher py.
- OBS Studio com obs-websocket 5.x.
- OBS a correr localmente.
- Aitum Vertical Plugin instalado e ativo no OBS. Para OBS 33, recomenda-se Aitum Vertical 1.6.7 ou superior; a versão 1.6.7 corrigiu o guardado de Backtrack no OBS 33.
- A canvas Aitum alvo deve corresponder a `aitum.canvas_width` e `aitum.canvas_height` (por defeito 1080×1920).
- Ollama local a correr em 127.0.0.1:11434.
- Modelo de visão qwen3-vl:4b-instruct já instalado no Ollama.
- O idioma de reconhecimento English (United States) instalado nas funcionalidades de idioma do Windows.
- Para gravação automática: Backtrack ativo no Aitum Vertical e resolução da canvas igual à definida em `aitum.canvas_width` / `aitum.canvas_height`.

Não são instalados modelos nem drivers. O instalador só cria um ambiente Python isolado dentro desta pasta e instala três dependências.

## Instalação

Abrir PowerShell normal (não é necessário executar como Administrador), ir para a raiz do clone e executar:

```powershell
Set-Location 'E:\Projectos\DMGhostClipper-QwenPoC'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\install.ps1'
```

O script cria experiments/qwen3vl/realtime_observer/.venv, instala as dependências, compila os módulos do Observer, Dashboard e Auto Highlights e executa os testes unitários.

## Preparar OBS pela primeira vez

1. Abrir OBS Studio.
2. Em Tools / Ferramentas → WebSocket Server Settings, ativar o servidor WebSocket.
3. Manter a porta local 4455 (por defeito) e definir uma palavra-passe.
4. Na lista de fontes OBS, confirmar que existe uma fonte direta de captura do Warzone (normalmente Game Capture). Evitar escolher a cena inteira com webcam, alertas ou overlays.
5. No Aitum Vertical → Settings → General, confirma a resolução da canvas (por defeito 1080×1920). No Aitum Vertical → Settings → Backtrack, ativa o Backtrack, define a duração em 60 segundos e confirma a Backtrack Recording Path. O observador não altera nem inicia/paralisa o buffer do Aitum.

## Selecionar a fonte OBS no Observer

A configuração inicial continua a ser feita uma vez:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\configure.ps1'
```

A seleção da fonte pode ser alterada em cada arranque pelo próprio dashboard:

1. Abre `INICIAR_DMGHOST_OBSERVER.bat`.
2. Introduz a palavra-passe do OBS e carrega em **CARREGAR FONTES DO OBS**.
3. Escolhe a fonte que contém o jogo e carrega em **TESTAR FONTE E INICIAR OBSERVER**.

Para jogar no PC, escolhe normalmente `Game Capture` (`game_capture`). Para a PS5, escolhe a fonte da capturadora — normalmente `Dispositivo de captura de vídeo` (`dshow_input`). Não escolhas a cena completa com webcam, alertas ou overlays, a menos que seja isso que pretendes analisar.

Antes de iniciar, o dashboard confirma que a fonte continua disponível e que o OBS devolve uma imagem válida. A escolha fica guardada em %APPDATA%\DMGhostClipperObserver\config.json e aparece no dashboard durante a sessão. A password nunca é guardada. Para mudar de fonte durante uma sessão, pára e volta a iniciar o Observer, escolhendo a outra fonte no arranque.

## Diagnóstico antes de jogar

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\doctor.ps1'
```

O diagnóstico verifica ligação WebSocket, fonte OBS e screenshot, Windows OCR e idioma inglês, Ollama e capacidade vision do modelo Qwen, pasta local para registos e, quando disponível, versão do Aitum Vertical e estado do Backtrack na resolução configurada.

## Painel visual — arranque recomendado

Depois de instalar e configurar o Observer uma vez, abre o ficheiro `INICIAR_DMGHOST_OBSERVER.bat` que está na raiz do projeto.

1. Abre uma janela própria para introduzir a palavra-passe OBS WebSocket.
2. A palavra-passe é enviada diretamente ao processo local e não é guardada em ficheiro nem nos logs.
3. Depois de o OBS, OCR, Ollama e Aitum estarem validados, a janela de password fecha e aparece o painel principal.
4. O painel mostra o estado do Observer, Backtrack, gravação vertical Aitum, número de pedidos de clips aceites, contagem decrescente de 10 segundos e cartões coloridos para eventos detetados.
5. O botão **PARAR OBSERVER** termina a sessão de forma controlada e envia o lote pendente uma única vez.

A luz **Gravação** representa o estado de gravação da canvas vertical do Aitum. A luz **Backtrack** representa o buffer de Backtrack. O contador **Clips** conta pedidos aceites pela API do Aitum; a API não confirma o fim da escrita do MP4 nem devolve o caminho final.

A duração do Backtrack continua a ser configurada diretamente nas definições do Aitum. Mantém 60 segundos, como definido para esta instalação. O Observer não altera essa definição. Nota técnica: a API de estado do Aitum devolve se o Backtrack está ativo, mas não devolve a duração configurada; por isso, o painel indica a duração esperada de 60 segundos, que deve ser confirmada manualmente nas definições do Aitum.

Se o painel indicar erro de autenticação, introduz novamente a palavra-passe WebSocket. Se indicar Backtrack vermelho, confirma no Aitum que o Backtrack está ativo.

## Arranque por consola — alternativa

Executa:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\start.ps1'
```

Este é o modo normal: **a gravação automática fica ativa por defeito e não é pedida uma segunda confirmação GUARDAR**. Só é pedida a palavra-passe WebSocket. Quando é aprovado um evento, começa uma janela de 10 segundos sem novos eventos; cada novo evento aprovado reinicia a contagem. Quando passam 10 segundos sem novos eventos, é enviado um único pedido ao Aitum para o conjunto de eventos acumulados.

O Backtrack do Aitum tem de estar ativo antes de iniciar. O observador verifica o estado através do vendor API e recusa guardar se o buffer não estiver ativo. Não inicia nem para o Backtrack automaticamente.

Os clips são guardados na pasta configurada em Aitum Vertical → Settings → Backtrack → Backtrack Recording Path, usando a duração definida em Backtrack Recording Length. A API confirma que o pedido foi aceite, mas não devolve o caminho final do ficheiro.

## Modo de observação sem guardar clips

Para analisar candidatos sem criar clips, usa explicitamente:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\start.ps1' -ObserveOnly
```

Este modo não envia pedidos de gravação ao Aitum. Termina com Ctrl+C. Analisa os registos em %USERPROFILE%\Videos\DMGhostClipperObserver\session-....

## Registos

Por sessão, cria uma pasta em %USERPROFILE%\Videos\DMGhostClipperObserver\ com:
- events.jsonl: candidatos OCR, sinais, decisão Qwen, incerteza e caminho do replay;
- candidate-frames/: screenshots de cada candidato para revisão manual;
- session.jsonl: modo e fim da sessão.

Os caminhos são locais. As decisões são sugestões de seleção de clips, não prova de kill.

## Auto Highlights — montagem local com OCR + Qwen

A análise usa **Windows OCR local + Qwen3-VL local**. O OCR percorre o HUD a cada segundo e identifica sinais explícitos como `ELIMINATION`, `2ND/3RD/4TH KILL`, `DOUBLE KILL`, `TRIPLE KILL`, `SQUAD WIPE`, `VICTORY`, `HEADSHOT` ou `ONE SHOT ONE KILL`. Estes sinais criam candidatos directamente; o Qwen não pode vetar uma eliminação que o OCR tenha reconhecido. `ENEMY DOWN/DOWNED` continua classificado apenas como derrube, nunca como kill confirmada.

Para vídeos verticais com webcam na metade superior e jogo na metade inferior, o extrator recorta primeiro a metade inferior. O OCR recebe a imagem completa do jogo e uma ampliação da zona habitual das medalhas/notificações HUD, com contraste e nitidez reforçados. O Qwen recebe uma amostra visual a cada 2 segundos, em folhas de contacto 2×2, para reduzir o número de chamadas; o OCR continua a analisar todos os fotogramas a cada segundo. O OCR amplia ainda a zona inferior central do HUD, onde surgem as contagens `2ND KILL`, `3RD KILL` e `4TH KILL`. O relatório guarda o texto OCR de cada amostra, incluindo quando não existem sinais reconhecidos. O Qwen também pode acrescentar momentos visuais sem texto HUD, mas pode omiti-los. Se uma resposta sair truncada, o sistema repete uma vez com JSON mais curto e limite de 900 tokens; se continuar a falhar, regista essa folha no relatório e prossegue para os restantes fotogramas e Backtracks, sem cancelar a montagem global.

Os candidatos próximos são fundidos, e as janelas seleccionadas usam por defeito 6 segundos antes e apenas 4 segundos depois do último sinal, reduzindo o tempo sem acção no fim de cada clip. O resultado é uma montagem vertical H.264/AAC a 1080×1920 e 60 FPS. Os originais são sempre só de leitura.

**Limites:** ainda não associa automaticamente os horários de `events.jsonl` aos Backtracks, nem agenda a montagem para o fim de cada sessão. O relatório guarda texto OCR, sinais detectados, respostas Qwen, fotogramas e intervalos para auditoria. O reconhecimento de texto depende da legibilidade do HUD e do idioma inglês instalado; os momentos puramente visuais continuam dependentes do Qwen.

Requisitos adicionais: FFmpeg e FFprobe no PATH; Ollama local com `qwen3-vl:4b-instruct` e capacidade vision; Windows OCR com English (United States) disponível. Não descarrega modelos nem usa serviços externos.

A partir da raiz do projecto, executa `CRIAR_DMGHOST_HIGHLIGHTS.bat` ou:

```powershell
$python = ".\experiments\qwen3vl\realtime_observer\.venv\Scripts\python.exe"
& $python ".\experiments\qwen3vl\realtime_observer\auto_highlights.py" --input-dir "D:\OBS" --output-dir "D:\OBS\DMGhostHighlights"
```

Para testar primeiro apenas o Backtrack em que houve a jogada, acrescenta `--file`:

```powershell
& $python ".\experiments\qwen3vl\realtime_observer\auto_highlights.py" --input-dir "D:\OBS" --output-dir "D:\OBS\DMGhostHighlights" --file "Backtrack 2026-12-06 21-14-52.mp4"
```

Por defeito, o OCR analisa a cada 1 segundo e o Qwen recebe uma amostra a cada 2 segundos; usa-se a metade inferior do vídeo, retêm-se momentos com score mínimo 3 e guardam-se 6 segundos antes e 4 segundos depois do último evento. O detector reconhece também contagens ordinais de kills (`2ND KILL`, `3RD KILL`, etc.). Podes analisar o fotograma completo com `--gameplay-region full`, ou aumentar a exigência para score 4 com `--minimum-score 4`. Os resultados ficam em `D:\OBS\DMGhostHighlights`: um MP4 final (apenas se houver momentos aprovados), uma pasta `analysis-...` com folhas de contacto, logs e `report.json`. Os ficheiros fonte nunca são movidos, renomeados nem apagados.

## Feedback / aprendizagem

A primeira versão guarda um rasto de evidências e decisões, mas **não altera automaticamente os pesos do Qwen**. O passo de aprendizagem seguinte será recolher classificações humanas (bom clip, clip inútil, leitura errada, derrube e não eliminação) e usar esse conjunto local para ajustar regras ou treinar um detetor especializado. Não vamos chamar "aprendizagem" a um simples prompt ou a uma falsa contagem de precisão.

## Resolução de problemas

- Connection refused: abre OBS e ativa o WebSocket Server.
- Authentication failed: confirma a palavra-passe do servidor WebSocket.
- Source not found: executa configure.ps1 e escolhe a fonte correta.
- Screenshot preto: seleciona uma fonte Game Capture ativa na cena do Warzone; não escolhas uma fonte que não esteja a receber imagem.
- Ollama/modelo indisponível: inicia o Ollama e confirma ollama list; não é feito qualquer download automático.
- Windows OCR sem inglês: instala English (United States) em Settings → Time & language → Language & region → Language options → Basic typing / Optical character recognition, quando disponível.
- Aitum Vertical não detetado: confirma que o plugin está ativo e que o OBS WebSocket está ligado; o diagnóstico mostra a versão.
- Backtrack inativo: ativa o Backtrack nas definições do Aitum e confirma que a sua condição de arranque está satisfeita (Always on ou gravação/transmissão ativa).
- Clip Aitum não aparece: confirma a pasta Backtrack Recording Path e a duração Backtrack Recording Length nas definições do Aitum. O pedido só é enviado após 10 segundos sem novos eventos; novos eventos reiniciam esta contagem.

## Segurança / isolamento

- O código OBS aceita apenas localhost, 127.0.0.1 ou ::1.
- A ligação Ollama é sempre 127.0.0.1:11434 e desativa leitura de proxy (trust_env=False).
- A palavra-passe OBS é pedida em cada sessão e nunca é gravada no config nem nos logs.
- A gravação automática é o comportamento normal; usa -ObserveOnly para observar sem guardar clips.
- Não importa módulos da aplicação de produção nem acede à base de dados original.
