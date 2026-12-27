# Called only by instalar.ps1 -IncludeAI
$ai = Join-Path $Root 'DMGhostClipper'
$aiPython = Join-Path $ai '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $aiPython)) {
    & $base -I -m venv "$ai\.venv"
    Check-Exit 'Ambiente IA'
}
& $aiPython -I -m pip --isolated --disable-pip-version-check install --only-binary=:all: --require-hashes -r "$PSScriptRoot\requirements-ia.txt"
Check-Exit 'Dependencias IA'
& $aiPython -I -m pip --isolated --disable-pip-version-check check
Check-Exit 'Dependencias IA'
$whisper = Join-Path $ai 'models\faster-whisper-base'
$portrait = Join-Path $homeApp 'models\selfie_segmentation.onnx'
[IO.Directory]::CreateDirectory($whisper) | Out-Null
[IO.Directory]::CreateDirectory((Split-Path -Parent $portrait)) | Out-Null
Get-VerifiedFile 'https://raw.githubusercontent.com/royshil/obs-backgroundremoval/3f8bc140e1c900903596a4769d59e966740b10c7/data/models/selfie_segmentation.onnx' $portrait '1511ab5564cb0ae179cba9bcad6ad931003ccc71656f11fd270967023678c6a5'
$files = @{
    'model.bin' = 'D01C3014881C9C6F3133C182F3D2887EB6CA1C789A7538C5C007196857A0A6A9'
    'config.json' = '56A6D8110D311F19C8F0471E562832C7527F146B567275BFCA59FCF7C184DA9A'
    'tokenizer.json' = 'FB7B63191E9BB045082C79FD742A3106A12C99513AB30DF4A0D47FA6CB6FD0AB'
    'vocabulary.txt' = '34CE3FE1C5041027B3F8D42912270993F986DBC4BB34CF27F951E34A1E453913'
}
foreach ($file in $files.Keys) {
    Get-VerifiedFile "https://huggingface.co/Systran/faster-whisper-base/resolve/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66/$file" (Join-Path $whisper $file) $files[$file]
}
& $aiPython -I -c "import sys,onnxruntime; from faster_whisper import WhisperModel; onnxruntime.InferenceSession(sys.argv[1],providers=['CPUExecutionProvider']); WhisperModel(sys.argv[2],device='cpu',compute_type='int8',local_files_only=True); print('OK - ONNX e Whisper')" $portrait $whisper
Check-Exit 'Carregamento de modelos IA'
