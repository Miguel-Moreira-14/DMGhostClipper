# Auditoria de consolidação — DMGhostPT Autonomous Creator
Data: 27-12-2026
Base auditada: recuperacao/clipper-2026-12-27 (f38cbfc15198c1d5d9a3761e18a9e47ef5435cfb)

## Conclusão executiva
Não existem três produtos independentes. Existem três cópias parcialmente divergentes do mesmo núcleo, mais uma experiência de Observer desktop e um editor nativo que ainda não estão ligados numa única aplicação. A consolidação deve ser seletiva, não uma fusão indiscriminada.

## Decisão técnica recomendada
1. Base de análise: usar o backend e frontend de Apps/DMGhostClipper como baseline para a integração. O núcleo Apps e QwenPoC tem SHA idêntico em main.py, engine.py, pipeline_v4.py, providers.py, test_phase4.py, frontend/src/main.jsx e package-lock.json (os módulos indicados foram comparados por blob SHA).
2. Não usar Projectos/DMGhostClipper como base: contém versões divergentes de engine.py, pipeline_v4.py e providers.py, sem evidência de vantagem que justifique reintroduzir essas diferenças.
3. Observer: preservar a versão Apps/DMGhostClipper/experiments/qwen3vl/realtime_observer como referência atual para integração OBS/Aitum. Tem testes próprios e configuração local; não o apresentar como produto autónomo ao utilizador.
4. Editor: recuperar seletivamente os módulos de edição que só aparecem na árvore QwenPoC: clip_editor.py, clip_render.py, clip_effects.py, clip_layers.py, clip_timeline.py, clip_player.py, clip_tools.py, editor_widgets.py, motion_controls.py, portrait_mask.py e clip_highlights.py, com os testes correspondentes. Não copiar a pasta inteira sem adaptação.
5. Produto final: um único desktop app e dashboard; Observer, análise, Content Director, editor e fila devem ser motores internos com um único estado de projeto, biblioteca, configuração e histórico.

## Evidência e estado atual
- O README da branch de recuperação afirma que não é uma distribuição pronta a instalar e que o instalador de raiz ainda não foi validado.
- A pasta Apps inclui uma aplicação FastAPI local com interface web na porta 8765 e um Observer Tkinter independente. O README da aplicação declara que exportação final, legendas, tradução, descrições sociais e hashtags ainda não estão implementadas nesse fluxo.
- O Observer Apps liga ao OBS WebSocket local, usa Windows OCR e pode pedir clips ao Aitum Backtrack. O README esclarece que a API do Aitum confirma a aceitação do pedido, mas não confirma a conclusão nem devolve o caminho final do ficheiro; é necessária reconciliação com a pasta de gravação.
- A árvore QwenPoC contém o editor nativo e vários testes de renderização, camadas, timeline e aprendizagem/revisão. Contudo clip_render.py e portrait_mask.py contêm referências a pastas irmãs/ambientes Python externos, o que torna o editor dependente da estrutura atual do repositório e impede a sua integração direta como componente autónomo.
- A versão QwenPoC e a versão Apps têm o mesmo requirements.txt do Observer, mas o conjunto de testes do editor não faz parte do workflow Windows atualmente guardado em Apps.
- O workflow presente declara gatilhos push para experiment/qwen3vl-poc, feature/v6-kill-sequences e install/clean-windows-setup; não inclui recuperacao/clipper-2026-12-27. A consulta de runs push para o commit de recuperação não devolveu execuções. Portanto não há CI verde comprovado para esta branch.
- Existe PR #1 em estado draft/open, criado para a PoC Qwen3-VL/Observer; não é aprovação de integração nem prova de validação local.

## Riscos / bloqueios a resolver antes de declarar pronto para utilização
1. Desacoplar o editor dos caminhos fixos SPEECH/WORKER/PYTHON e de pastas irmãs; fornecer serviços de media/modelos via configuração da aplicação.
2. Integrar o editor no shell desktop e no modelo de dados central; hoje a UI do Observer Apps não importa o clip_editor da QwenPoC.
3. Definir um contrato comum entre evento/candidato, clip, projeto de edição e artefacto exportado, com IDs, timestamps da fonte, proveniência e revisão.
4. Garantir que o pipeline de análise, o Observer e o editor usam uma única biblioteca/DB e paths geridos; não manter três stores independentes.
5. Acrescentar testes do editor ao CI Windows e testar renderizações com FFmpeg real.
6. Corrigir/documentar o fluxo de instalação: a documentação de recuperação manda clonar o ramo install/clean-windows-setup, e não esta branch; a instalação limpa deve ser testada num Windows 11 limpo antes de qualquer migração ou remoção da instalação existente.
7. Testes locais ainda obrigatórios: OBS WebSocket, Aitum Backtrack, OCR Windows, Ollama/modelos, caminhos reais de gravação, RX 9070 XT/AMF e reinício/retoma. O GitHub não consegue provar estes comportamentos de hardware.
8. O modelo atual de análise é amostrado e as próprias docs dizem que a confiança é heurística, não probabilidade calibrada; manter revisão humana e não prometer deteção total.

## Plano de integração recomendado
### Etapa A — baseline e contratos
- Criar uma branch de integração a partir desta recuperação.
- Marcar Apps como baseline de backend/frontend e Observer.
- Criar testes de regressão que fixem os comportamentos v4 antes de alterar código.
- Documentar contratos para MediaAsset, MatchSession, Observation, CombatEvent, HighlightCandidate, EditProject, RenderJob e PublishedPackage.

### Etapa B — editor como motor interno
- Portar apenas os módulos e testes de editor necessários.
- Substituir referências a pastas irmãs por interfaces/configuração central.
- Implementar persistência de projeto não destrutiva e assets com referências estáveis aos originais.
- Integrar render queue, cancelamento, progresso e recuperação de jobs.

### Etapa C — aplicação desktop única
- Unificar Observer e editor numa única janela/dashboard, mantendo os processos de análise/render isolados internamente quando necessário.
- Um único Content DNA DMGhostPT para branding, idioma PT/EN, formatos e presets.
- Preparação automática de publicações, com aprovação humana obrigatória antes de publicar.

### Etapa D — qualidade e autonomia
- Validar ficheiros exportados com FFprobe: duração, resolução, FPS, streams, áudio e integridade.
- Persistir fila, cache/idempotência, retoma após reinício, logs e espaço em disco.
- Testar com VODs reais de várias durações e validar falsos positivos/negativos por revisão humana.
- Só depois marcar uma versão como utilizável e preparar instalador final.

## Critério de passagem
A auditoria de código e estrutura está concluída ao nível de leitura remota do repositório. A implementação não está concluída. A próxima etapa autorizada tecnicamente é a Etapa A numa branch de integração; nenhuma instalação local, teste real com OBS/Aitum ou validação de hardware pode ser certificada apenas pelo GitHub.

## Fontes internas
- README.md da raiz da branch de recuperação.
- Apps/DMGhostClipper/README.md, docs/FASE4.md e docs/INSTALACAO_WINDOWS_LIMPA.md.
- Apps/DMGhostClipper/experiments/qwen3vl/realtime_observer/README.pt-PT.md.
- Projectos/DMGhostClipper-QwenPoC/experiments/qwen3vl/realtime_observer/clip_render.py e portrait_mask.py.
- .github/workflows/realtime-observer-tests.yml.
