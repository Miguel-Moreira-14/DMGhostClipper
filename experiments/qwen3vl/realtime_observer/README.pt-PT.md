# DMGhostClipper — Observador em tempo real (PoC local)

**Estado:** protótipo experimental para primeira instalação e teste controlado.

Este módulo é autónomo e não importa a aplicação de produção, não abre a base de dados da aplicação e não altera as pastas da aplicação. Fica em experiments/qwen3vl/realtime_observer/.

## O que faz nesta versão

1. Liga ao OBS Studio através do obs-websocket 5.x em 127.0.0.1:4455.
2. Captura screenshots diretamente da fonte OBS escolhida (recomendado: a fonte de captura do Warzone, normalmente Game Capture).
3. Analisa a imagem com Windows OCR inglês, localmente, duas vezes por segundo por defeito.
4. Captura a imagem para OCR a 1 imagem por segundo, em 1280×720, para reduzir a carga de captura.
5. Sinais explícitos do HUD (ENEMY DOWNED, ENEMY KILLED, ELIMINATION, DOUBLE KILL, TRIPLE KILL, SQUAD WIPE e VICTORY) recomendam diretamente um clip; o Qwen não pode vetar estes sinais.
6. Só chama o Qwen para candidatos ambíguos, como HEADSHOT sem uma mensagem explícita de evento. Envia-lhe uma imagem reduzida, no máximo 1280×720, e uma resposta curta.
   - O contexto inicial é 8192 tokens. Se uma configuração antiga em 4096 for rejeitada pelo Ollama por falta de contexto, o observador repete automaticamente o pedido uma vez com 8192. Não repete erros de outro tipo.
6. No modo automático, quando o Qwen aprova, espera o período pós-acontecimento e pede ao OBS para guardar o Replay Buffer.
7. Regista cada candidato, a decisão, a incerteza e o caminho do replay em JSONL.

**Limites importantes desta primeira versão:** a deteção é acionada por texto HUD. Não promete detetar todos os momentos visuais (clutch, jogadas engraçadas ou combates sem texto). O Qwen é conservador, mas pode errar. Os sinais explícitos do HUD são tratados como eventos de clip por regra determinística; enemy_downed nunca é convertido em kill confirmada. O sistema não confirma identidade do alvo nem contagem de kills.

## Qualidade e impacto no jogo

- A imagem enviada à IA é um screenshot separado da fonte OBS. Não altera a imagem apresentada no monitor nem reencoda a gravação do jogo.
- Os screenshots de análise são enviados diretamente do Python para o Windows OCR através de memória (Base64 + stream WinRT), sem criar ficheiros temporários no disco. Os frames dos candidatos enviados ao Qwen são guardados apenas localmente para auditoria.
- Os clips guardados são produzidos pelo Replay Buffer do OBS, usando as definições de gravação do OBS. A qualidade final depende dessas definições; o observador não consegue tornar lossless uma gravação configurada com compressão.
- O perfil de baixo impacto limita a captura a 1280×720, qualidade JPEG 78 e 1 screenshot/s. O Qwen recebe no máximo uma imagem reduzida por candidato, contexto até 4096 tokens e resposta curta; só existe um pedido Qwen pendente de cada vez.
- Os três frames originais do candidato continuam guardados localmente para auditoria, sem serem enviados todos ao Qwen.
- Não existem serviços cloud, upload, telemetria, proxy ou fallback externo. O Ollama é fixado em http://127.0.0.1:11434.

## Requisitos

- Windows 11 (Windows OCR / WinRT).
- Python 3.12 x64 e Python Launcher py.
- OBS Studio com obs-websocket 5.x.
- OBS a correr localmente.
- Ollama local a correr em 127.0.0.1:11434.
- Modelo de visão qwen3-vl:4b-instruct já instalado no Ollama.
- O idioma de reconhecimento English (United States) instalado nas funcionalidades de idioma do Windows.
- Para gravação automática: Replay Buffer ativado nas definições do OBS.

Não são instalados modelos nem drivers. O instalador só cria um ambiente Python isolado dentro desta pasta e instala três dependências.

## Instalação

Abrir PowerShell normal (não é necessário executar como Administrador), ir para a raiz do clone e executar:

```powershell
Set-Location 'E:\Projectos\DMGhostClipper-QwenPoC'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\install.ps1'
```

O script cria experiments/qwen3vl/realtime_observer/.venv, instala as dependências, compila os dois módulos e executa os testes unitários.

## Preparar OBS pela primeira vez

1. Abrir OBS Studio.
2. Em Tools / Ferramentas → WebSocket Server Settings, ativar o servidor WebSocket.
3. Manter a porta local 4455 (por defeito) e definir uma palavra-passe.
4. Na lista de fontes OBS, confirmar que existe uma fonte direta de captura do Warzone (normalmente Game Capture). Evitar escolher a cena inteira com webcam, alertas ou overlays.
5. Para gravação automática, abrir Settings → Output → Replay Buffer, ativar o Replay Buffer e definir Maximum Replay Time para pelo menos 60 segundos. Aplicar definições de gravação com qualidade adequada. O observador não altera estas opções.

## Configurar a fonte do jogo

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\configure.ps1'
```

O assistente liga ao OBS, pede a palavra-passe sem a guardar, mostra as fontes de entrada e permite selecionar a fonte do jogo. Depois valida que o OBS consegue devolver uma imagem. A configuração fica em %APPDATA%\DMGhostClipperObserver\config.json; a palavra-passe não fica guardada.

Se a fonte não devolver uma imagem real do jogo, escolhe outra entrada em OBS e volta a configurar (move ou renomeia primeiro o config existente apenas se quiseres recomeçar).

## Diagnóstico antes de jogar

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\doctor.ps1'
```

O diagnóstico verifica ligação WebSocket, fonte OBS e screenshot, Windows OCR e idioma inglês, Ollama e capacidade vision do modelo Qwen e pasta local para registos.

Se o Replay Buffer não estiver configurado, o diagnóstico avisa; o modo de observação continua a poder ser testado.

## Primeiro teste — observação sem guardar clips

Executar:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\start.ps1'
```

É pedida a palavra-passe WebSocket. Entra no Warzone e joga normalmente. O programa mostra os candidatos detetados, espera o Qwen e regista decisões. **Este modo não guarda clips nem inicia/altera o Replay Buffer.**

Termina com Ctrl+C. Analisa os registos em %USERPROFILE%\Videos\DMGhostClipperObserver\session-....

## Segundo teste — guardar clips aprovados pela IA

Só depois de confirmares que a fonte e os candidatos fazem sentido, executa:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\experiments\qwen3vl\realtime_observer\start.ps1' -AutoSave
```

O programa pede que escrevas exatamente GUARDAR para ativar a gravação automática.

O Replay Buffer tem de estar ativado nas definições do OBS e configurado para pelo menos 60 segundos. Se já estiver ativo antes de iniciar, o observador deixa-o ativo quando termina. Se o observador o iniciar, tenta pará-lo ao terminar.

**Nota:** o tamanho dos clips é o tempo máximo do Replay Buffer configurado no OBS. A primeira versão não corta automaticamente os 60 segundos em segmentos mais curtos.

## Registos

Por sessão, cria uma pasta em %USERPROFILE%\Videos\DMGhostClipperObserver\ com:
- events.jsonl: candidatos OCR, sinais, decisão Qwen, incerteza e caminho do replay;
- candidate-frames/: screenshots de cada candidato para revisão manual;
- session.jsonl: modo e fim da sessão.

Os caminhos são locais. As decisões são sugestões de seleção de clips, não prova de kill.

## Feedback / aprendizagem

A primeira versão guarda um rasto de evidências e decisões, mas **não altera automaticamente os pesos do Qwen**. O passo de aprendizagem seguinte será recolher classificações humanas (bom clip, clip inútil, leitura errada, derrube e não eliminação) e usar esse conjunto local para ajustar regras ou treinar um detetor especializado. Não vamos chamar "aprendizagem" a um simples prompt ou a uma falsa contagem de precisão.

## Resolução de problemas

- Connection refused: abre OBS e ativa o WebSocket Server.
- Authentication failed: confirma a palavra-passe do servidor WebSocket.
- Source not found: executa configure.ps1 e escolhe a fonte correta.
- Screenshot preto: seleciona uma fonte Game Capture ativa na cena do Warzone; não escolhas uma fonte que não esteja a receber imagem.
- Ollama/modelo indisponível: inicia o Ollama e confirma ollama list; não é feito qualquer download automático.
- Windows OCR sem inglês: instala English (United States) em Settings → Time & language → Language & region → Language options → Basic typing / Optical character recognition, quando disponível.
- Replay Buffer not available: ativa-o manualmente em OBS → Settings → Output → Replay Buffer. Não é suficiente ter apenas Recording ativo.

## Segurança / isolamento

- O código OBS aceita apenas localhost, 127.0.0.1 ou ::1.
- A ligação Ollama é sempre 127.0.0.1:11434 e desativa leitura de proxy (trust_env=False).
- A palavra-passe OBS é pedida em cada sessão e nunca é gravada no config nem nos logs.
- O observador não começa a guardar clips sem o parâmetro -AutoSave e confirmação GUARDAR.
- Não importa módulos da aplicação de produção nem acede à base de dados original.
