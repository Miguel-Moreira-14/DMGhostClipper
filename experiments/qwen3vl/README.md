# DMGhost Qwen3-VL isolated PoC

This experiment is intentionally independent from the DMGhost Clipper application.

- It does not import `backend.app`, instantiate the application, use the product SQLite database, or write under the product data directory.
- Inputs are read-only source media. Outputs are written only under `experiments/qwen3vl/output`.
- Inference uses only Ollama's loopback endpoint `http://127.0.0.1:11434`.
- Model downloads are explicit PowerShell actions, not runtime side effects.
- No external media APIs, cloud fallback, telemetry, or upload paths are implemented.

## Workflow

1. Read `docs/POC_QWEN3VL.md`.
2. Run `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/poc-qwen-setup.ps1`.
3. Create the manifest with the absolute VOD path and six clip paths.
4. Freeze the 12 windows, inspect `output/selection.json`, and extract frames.
5. Run local inference against Qwen and, when available, Gemma.
6. Generate the blind-review HTML, review it, and then generate the Markdown/JSON summary. After exporting the review file from the browser, copy it to `output/review-results.json` before running `report`.

The Qwen setup creates a standalone venv and downloads only `qwen3-vl:4b-instruct` through the already installed local Ollama. It does not update Ollama, drivers, or global Python packages.

## Commands

From repository root:

```powershell
$py = '.\experiments\qwen3vl\.venv\Scripts\python.exe'
& $py .\experiments\qwen3vl\poc_qwen.py manifest --vod 'CAMINHO_COMPLETO_DO_VOD' --clips 'D:\OBS\2026-10-10 22-00-39.mkv' 'D:\OBS\2026-10-10 23-47-05.mkv' 'D:\OBS\2026-10-12 22-53-10.mkv' 'D:\OBS\2026-10-12 22-57-07.mkv' 'D:\OBS\2026-10-12 23-25-55.mkv' 'D:\OBS\2026-10-12 23-29-31.mkv'
& $py .\experiments\qwen3vl\poc_qwen.py select
& $py .\experiments\qwen3vl\poc_qwen.py extract
& $py .\experiments\qwen3vl\poc_qwen.py run
& $py .\experiments\qwen3vl\poc_qwen.py review
& $py .\experiments\qwen3vl\poc_qwen.py report
```

The VOD path is intentionally not guessed. Use the actual path of the original 15-minute VOD. The six paths above reflect the source names recorded in the prior audit; confirm they still exist before executing.

If Gemma is unavailable, the script reports that it can only test Qwen and the direct comparison is incomplete. If inference fails, the experiment stops and preserves partial results. The script refuses to overwrite an existing results file.

Copy the downloaded blind review file to `experiments/qwen3vl/output/review-results.json` before generating the review summary with human judgements. No precision/recall is calculated from this sample.

The setup preflights that the existing `gemma3:4b` model is installed and declares vision before downloading Qwen. It stops before the Qwen download if the comparator is missing.
