# PoC isolada — Qwen3-VL 4B

## Segurança
A experiência vive em `experiments/qwen3vl`. Não importa a aplicação, não abre a SQLite do produto e não escreve em `data/`, `backend/` ou `frontend/`. Entradas de vídeo são só leitura; outputs ficam em `experiments/qwen3vl/output`. FFmpeg é chamado sem shell e o Ollama é acedido apenas em `127.0.0.1:11434`, com `trust_env=False`. Não existe provider cloud.

## Modelos
Qwen: `qwen3-vl:4b-instruct`. Comparador: `gemma3:4b`, apenas se instalado e com capability `vision`. O digest completo observado é guardado no relatório.

## Amostragem
VOD: seis janelas determinadas automaticamente (uniformes, atividade visual e exploração). Clips: uma janela por ficheiro. Seed fixa. A seleção não consulta timestamps de referência nem rótulos antigos. Cada janela contém sete frames cronológicos ao longo de aproximadamente 12 segundos.

## Inferência e orçamento
Duas repetições por modelo/janela: 48 chamadas máximas. Temperatura 0, contexto 8192, máximo 800 tokens e concorrência 1. Os controlos adicionais até ao limite total de 56 ficam reservados e não são executados automaticamente nesta versão.

## Avaliação
Validação JSON e índices separada da avaliação factual. Revisão cega correto/incerto/errado, sem pedir timestamps. Sem revisão humana, apenas compatibilidade técnica/consistência; nunca declarar precisão ou recall. Sem integração com a Fase 4.

## Instalação
Consultar `scripts/poc-qwen-setup.ps1`. Requer 10 GB livres. Cria um venv independente e instala apenas dependências da PoC. Download do modelo através do Ollama apenas após verificar endpoint e modelo existente. Não atualiza drivers nem Ollama.