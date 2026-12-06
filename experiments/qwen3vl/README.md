# DMGhost Qwen3-VL isolated PoC

This experiment is intentionally independent from the DMGhost Clipper application.

- It does not import `backend.app`, instantiate the application, use the product SQLite database, or write under the product data directory.
- Inputs are read-only source media. Outputs are written only under the experiment output directory (default `experiments/qwen3vl/output`; optional `DMGHOST_QWEN_OUT` override supports isolated retries).
- Inference uses only Ollama's loopback endpoint `http://127.0.0.1:11434`.
- Model downloads are explicit PowerShell actions, not runtime side effects.
- No external media APIs, cloud fallback, telemetry, or upload paths are implemented.

## Workflow

1. Read `docs/POC_QWEN3VL.md`.
2. Run `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/poc-qwen-setup.ps1`.
3. Create the manifest with the absolute VOD path and six clip paths.
4. Freeze the 12 windows, inspect `output/selection.json`, and extract frames.
5. For a retry, copy the existing manifest, selection, frames and review clips to a new output directory, set `DMGHOST_QWEN_OUT`, and run the paired `pilot` first.
6. Only after both pilot calls return valid JSON, run the full paired inference.
7. Generate the blind-review HTML, review it, and then generate the Markdown/JSON summary. After exporting the review file from the browser, copy it to the active output directory as `review-results.json` before running `report`.

The Qwen setup creates a standalone venv and downloads only `qwen3-vl:4b-instruct` through the already installed local Ollama. It does not update Ollama, drivers, or global Python packages.

## Context-limit retry

The first run used `num_ctx=8192`; its Qwen calls consumed 7,946–7,960 prompt tokens and left only 232–246 generation tokens. The retry keeps the original seven 1280-pixel frames and requests `num_ctx=16384` with `num_predict=1200`. It does not modify or delete the first run.

From repository root, copy the existing inputs to a new output directory and set the override:

```powershell
$Project = (Get-Location).Path
$SourceOut = Join-Path $Project 'experiments\qwen3vl\output'
$TargetOut = Join-Path $Project 'experiments\qwen3vl\output-ctx16k'

if (Test-Path $TargetOut) {
    throw 'A pasta output-ctx16k já existe. Não vou sobrescrevê-la.'
}

New-Item -ItemType Directory -Path $TargetOut | Out-Null
foreach ($Name in @('manifest.json', 'selection.json', 'frames.json', 'frames', 'review-clips')) {
    Copy-Item (Join-Path $SourceOut $Name) -Destination $TargetOut -Recurse
}

$env:DMGHOST_QWEN_OUT = $TargetOut
$py = '.\experiments\qwen3vl\.venv\Scripts\python.exe'
& $py .\experiments\qwen3vl\poc_qwen.py pilot
```

The pilot calls both models once on W07 (the first window that previously returned HTTP 400). It writes only `pilot-results.jsonl` and pilot resource samples. It stops after the first inference error. Do not start the full run until both pilot entries have `valid=true` and `done_reason` is not `length`. The full run then writes `results.jsonl` in the same isolated output directory. With the override still set, `review` and `report` use that directory too.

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
