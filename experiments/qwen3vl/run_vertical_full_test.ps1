param(
    [string]$Video = 'E:\Projectos\DMGhostClipper-QwenPoC\experiments\qwen3vl\input\teste.mp4',
    [string]$OutputDirectory = 'E:\Projectos\DMGhostClipper-QwenPoC\experiments\DMGHOST_VERTICAL_FULL_TEST',
    [switch]$Resume
)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $Root

$CurrentBranch = (& git branch --show-current).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Não consegui identificar a branch Git atual.' }
if ($CurrentBranch -ne 'experiment/qwen3vl-poc') {
    throw "Estás na branch '$CurrentBranch'. Executa: git switch experiment/qwen3vl-poc"
}

Write-Host ''
Write-Host '===== ATUALIZAR BRANCH EXPERIMENTAL =====' -ForegroundColor Cyan
& git pull --ff-only origin experiment/qwen3vl-poc
if ($LASTEXITCODE -ne 0) { throw 'Falhou o git pull. Não iniciei a análise.' }

$Py = Join-Path $Root 'experiments\qwen3vl\.venv\Scripts\python.exe'
$Video = [IO.Path]::GetFullPath($Video)
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
if (-not (Test-Path -LiteralPath $Py -PathType Leaf)) {
    throw "Ambiente Python do projeto não encontrado: $Py"
}
if (-not (Test-Path -LiteralPath $Video -PathType Leaf)) {
    throw "Vídeo de origem não encontrado: $Video"
}

$ExpectedHash = 'B902A3A150D1B60D8C6D79E12D5E205A72FB03A656182B6BFFBDA38D40C0EC7D'
$ActualHash = (Get-FileHash -LiteralPath $Video -Algorithm SHA256).Hash
if ($ActualHash -ne $ExpectedHash) {
    throw "O SHA256 do vídeo não corresponde ao ficheiro validado anteriormente. Obtido: $ActualHash. Não vou iniciar a análise."
}

$FFmpegBin = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages\Gyan.FFmpeg.Shared_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.1-full_build-shared\bin'
$FFprobe = Join-Path $FFmpegBin 'ffprobe.exe'
if (-not (Test-Path -LiteralPath $FFprobe -PathType Leaf)) {
    throw "FFprobe 9.1 não encontrado: $FFprobe"
}
$ProbeJson = & $FFprobe -v error -select_streams v:0 -show_entries stream=width,height -of json $Video
if ($LASTEXITCODE -ne 0) { throw 'FFprobe não conseguiu ler o vídeo.' }
$Probe = $ProbeJson | ConvertFrom-Json
$VideoStream = $Probe.streams | Select-Object -First 1
if ($VideoStream.width -ne 1080 -or $VideoStream.height -ne 1920) {
    throw "Esperava vídeo vertical 1080x1920, mas encontrei $($VideoStream.width)x$($VideoStream.height)."
}

if (Test-Path -LiteralPath $OutputDirectory) {
    if (-not $Resume) {
        throw "A pasta de resultados já existe: $OutputDirectory. Usa -Resume para continuar a mesma experiência."
    }
    if (-not (Test-Path -LiteralPath (Join-Path $OutputDirectory 'hud-scan'))) {
        throw "A pasta existe, mas não contém hud-scan. Não vou assumir que é uma análise retomável."
    }
} else {
    if ($Resume) { throw "Não existe uma análise para retomar em: $OutputDirectory" }
}

$PreviousOutput = $env:DMGHOST_QWEN_OUT
$env:DMGHOST_QWEN_OUT = $OutputDirectory
try {
    Write-Host ''
    Write-Host '===== TESTES UNITÁRIOS =====' -ForegroundColor Cyan
    & $Py -m unittest discover -s '.\experiments\qwen3vl' -p 'test_*.py' -v
    if ($LASTEXITCODE -ne 0) { throw 'Os testes unitários falharam. A varredura não foi iniciada.' }

    Write-Host ''
    Write-Host '===== PRÉ-VERIFICAÇÃO QWEN LOCAL =====' -ForegroundColor Cyan
    & $Py '.\experiments\qwen3vl\review_vertical_candidates.py' --check-model
    if ($LASTEXITCODE -ne 0) { throw 'O Qwen local não passou a pré-verificação. Não iniciei a varredura.' }

    if (-not (Test-Path -LiteralPath $OutputDirectory)) {
        New-Item -ItemType Directory -Path $OutputDirectory | Out-Null
    }

    Write-Host ''
    Write-Host '===== VARREDURA INTEGRAL DO HUD (4 FPS) =====' -ForegroundColor Cyan
    $ScanArgs = @(
        '.\experiments\qwen3vl\warzone_hud_scan.py',
        '--video', $Video,
        '--fps', '4',
        '--profile', 'vertical_banner'
    )
    if ($Resume) { $ScanArgs += '--resume' }
    & $Py @ScanArgs
    if ($LASTEXITCODE -ne 0) {
        throw 'A varredura falhou. Se source.json indicar extraction_complete=true, retoma com -Resume. Se a extração FFmpeg ficou incompleta, usa um OutputDirectory novo para preservar a pasta parcial.'
    }

    $Scan = Join-Path $OutputDirectory 'hud-scan'

    Write-Host ''
    Write-Host '===== AGRUPAR CANDIDATOS VISUAIS =====' -ForegroundColor Cyan
    & $Py '.\experiments\qwen3vl\vertical_hud_candidates.py' --scan-dir $Scan
    if ($LASTEXITCODE -ne 0) { throw 'O filtro visual falhou.' }

    Write-Host ''
    Write-Host '===== REVISÃO LITERAL COM QWEN LOCAL =====' -ForegroundColor Cyan
    $ReviewArgs = @(
        '.\experiments\qwen3vl\review_vertical_candidates.py',
        '--scan-dir', $Scan,
        '--source-offset-seconds', '0'
    )
    if ($Resume -or (Test-Path (Join-Path $Scan 'qwen-candidate-review.json'))) {
        $ReviewArgs += '--resume'
    }
    & $Py @ReviewArgs
    if ($LASTEXITCODE -ne 0) { throw 'A revisão Qwen falhou. Para continuar sem perder inferências anteriores, executa com -Resume.' }

    Write-Host ''
    Write-Host '===== CLASSIFICAÇÃO SEMÂNTICA FINAL =====' -ForegroundColor Cyan
    $SemanticReport = Join-Path $Scan 'vertical-semantic-report.json'
    if (-not (Test-Path -LiteralPath $SemanticReport)) {
        & $Py '.\experiments\qwen3vl\vertical_hud_semantics.py' --scan-dir $Scan --source-offset-seconds 0
        if ($LASTEXITCODE -ne 0) { throw 'A classificação semântica falhou.' }
    } else {
        Write-Host "O relatório semântico já existe e não será substituído: $SemanticReport"
    }

    Write-Host ""
    Write-Host "===== RESUMO DO TESTE INTEGRAL =====" -ForegroundColor Green
    $ScanSummaryPath = Join-Path -Path $Scan -ChildPath "summary.json"
    $QwenSummaryPath = Join-Path -Path $Scan -ChildPath "qwen-candidate-review-summary.json"
    Get-Content -LiteralPath $ScanSummaryPath -Raw
    Get-Content -LiteralPath $QwenSummaryPath -Raw
    $Semantic = Get-Content -LiteralPath $SemanticReport -Raw | ConvertFrom-Json
    $Semantic | Select-Object source_offset_seconds, frames_reviewed, candidate_groups, group_classification_counts | Format-List
    $Semantic.groups |
        Select-Object group_id, first_seen_source_seconds, last_seen_source_seconds, classification, reviewed_frame_count |
        Format-Table -AutoSize

    Write-Host ""
    Write-Host "Resultados guardados em: $Scan" -ForegroundColor Green
}
finally {
    if ($null -eq $PreviousOutput) {
        Remove-Item Env:\DMGHOST_QWEN_OUT -ErrorAction SilentlyContinue
    } else {
        $env:DMGHOST_QWEN_OUT = $PreviousOutput
    }
}
