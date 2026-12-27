[CmdletBinding()]
param(
    [string]$Root = (Join-Path $env:LOCALAPPDATA 'DMGhostPT\Clipper'),
    [string]$ShortcutDir = [Environment]::GetFolderPath('Desktop'),
    [switch]$Isolated,
    [switch]$IncludeAI, [switch]$TestAll
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Root = [IO.Path]::GetFullPath($Root)
if ($Root.StartsWith('\\') -or $Root.Length -gt 110) { throw 'Escolhe uma pasta local com caminho mais curto.' }
if ($Isolated) {
    $env:APPDATA = Join-Path $Root 'test-profile'
    $ShortcutDir = Join-Path $Root 'test-desktop'
}
function Check-Exit([string]$step) {
    if ($LASTEXITCODE -ne 0) { throw "$step falhou (codigo $LASTEXITCODE)." }
}
function Get-VerifiedFile($url,$file,$hash) {
    if ((Test-Path -LiteralPath $file) -and (Get-FileHash -LiteralPath $file).Hash -eq $hash) { return }
    foreach ($address in @($url)) {
        $tmp = "$file.$([guid]::NewGuid()).part"
        Write-Host "A transferir $([IO.Path]::GetFileName($file)) de $(([uri]$address).Host)..."
        try {
            $curl = "$env:SystemRoot\System32\curl.exe"
            if (Test-Path -LiteralPath $curl) {
                & $curl -q --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --connect-timeout 15 --speed-limit 1024 --speed-time 30 --max-time 900 --retry 1 --output $tmp $address
                Check-Exit 'Transferencia'
            } else {
                Invoke-WebRequest -UseBasicParsing -Uri $address -OutFile $tmp -TimeoutSec 300
            }
            if ((Get-FileHash -LiteralPath $tmp).Hash -ne $hash) { throw 'SHA-256 inesperado.' }
            Move-Item -LiteralPath $tmp -Destination $file -Force
            return
        } catch {
            Write-Warning $_.Exception.Message
        }
    }
    throw "Nao foi possivel obter e verificar $file. Repete a instalacao."
}
$marker = Join-Path $Root '.dmghost-install'
if ((Test-Path -LiteralPath $marker) -and ((Get-Content -LiteralPath $marker -Raw).Trim() -ne 'DMGhostPT-1')) { throw 'Marca de instalacao desconhecida.' }
if ((Test-Path -LiteralPath $Root) -and !(Test-Path -LiteralPath $marker) -and (Get-ChildItem -LiteralPath $Root -Force)) {
    throw 'Destino ocupado por outra instalacao. Nada foi substituido.'
}
if (Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($Root+'\',[StringComparison]::OrdinalIgnoreCase) -ge 0 }) {
    throw 'Fecha o Clipper antes de atualizar.'
}
$cache = Join-Path $Root 'cache'
$bin = Join-Path $Root 'bin'
foreach ($dir in @($Root,$cache,$bin,$ShortcutDir)) { [IO.Directory]::CreateDirectory($dir) | Out-Null }
'DMGhostPT-1' | Set-Content -LiteralPath $marker -Encoding ascii
Write-Host '[1/5] Python 3.12 x64 e Tk'
function Find-Python {
    $choices = @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe","$env:ProgramFiles\Python312\python.exe")
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        $ErrorActionPreference = "Continue"
        $found = & py.exe -3.12 -c "import sys; print(sys.executable)" 2>$null
        $ErrorActionPreference = "Stop"
        if ($LASTEXITCODE -eq 0 -and $found) { $choices += $found }
    }
    foreach ($candidate in $choices) {
        if (Test-Path -LiteralPath $candidate) {
            & $candidate -I -c "import tkinter,sys,struct; assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8"
            if ($LASTEXITCODE -eq 0) { return $candidate }
        }
    }
}
$base = Find-Python
if (!$base) {
    if ($Isolated) { throw 'Python 3.12 x64 com Tk ausente. Teste isolado sem instalacao global.' }
    $setup = Join-Path $cache 'python312.exe'
    Get-VerifiedFile 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' $setup '67B5635E80EA51072B87941312D00EC8927C4DB9BA18938F7AD2D27B328B95FB'
    if ((Get-AuthenticodeSignature -FilePath $setup).Status -ne 'Valid') { throw 'Assinatura do Python invalida.' }
    $process = Start-Process -FilePath $setup -Wait -WindowStyle Hidden -PassThru -ArgumentList '/quiet /norestart InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Include_tcltk=1 Include_pip=1 Shortcuts=0 AssociateFiles=0'
    if ($process.ExitCode -ne 0) { throw "Python devolveu $($process.ExitCode). Se for 3010 reinicia e repete." }
    $base = Find-Python
    if (!$base) { throw 'Python 3.12 x64 com Tk nao encontrado.' }
}
Write-Host '[2/5] FFmpeg e FFprobe privados do Clipper'
$archive = Join-Path $cache 'ffmpeg.zip'
Get-VerifiedFile @('https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip','https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.zip') $archive 'B9BBBB3ACECE000CBEEC994F856649354E52C773807841E78908374B24D658FD'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($archive)
try {
    foreach ($file in 'ffmpeg.exe','ffprobe.exe','LICENSE') {
        $entry = $zip.Entries | Where-Object { $_.Name -eq $file } | Select-Object -First 1
        if (!$entry) { throw "Falta $file no pacote FFmpeg." }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,(Join-Path $bin $file),$true)
    }
} finally { $zip.Dispose() }
$env:Path = "$bin;$env:Path"
& "$bin\ffmpeg.exe" -version | Out-Null
Check-Exit 'FFmpeg'
& "$bin\ffprobe.exe" -version | Out-Null
Check-Exit 'FFprobe'
Write-Host '[3/5] Instalar o painel nativo e dependencias privadas'
$homeApp = Join-Path $Root 'app'
$folder = Join-Path $homeApp 'experiments\qwen3vl\realtime_observer'
[IO.Directory]::CreateDirectory($homeApp) | Out-Null
Get-ChildItem -LiteralPath "$PSScriptRoot\app" -Force | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $homeApp -Recurse -Force
}
$venv = Join-Path $folder '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) {
    & $base -I -m venv $venv
    Check-Exit 'Ambiente Python'
}
& $python -I -m pip --isolated --disable-pip-version-check install --only-binary=:all: --require-hashes -r "$PSScriptRoot\requirements-win64.txt"
Check-Exit 'Dependencias'
& $python -I -m pip --isolated --disable-pip-version-check check
Check-Exit 'Validacao de dependencias'
Write-Host '[4/5] Compilar o lancador e verificar o editor'
Push-Location -LiteralPath $folder
try {
    $exe = Join-Path $folder 'DMGhostPT Clipper.exe'
    $compiler = "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    & $compiler /nologo /target:winexe "/out:$exe" /win32icon:assets\DMGhostPT.ico /reference:System.Windows.Forms.dll ClipperLauncher.cs
    Check-Exit 'Lancador'
    & $python -B verify_install.py
    Check-Exit 'Teste do editor'
    if ($TestAll) {
        & $python -B -m unittest discover -q
        Check-Exit 'Testes do Clipper'
    }
} finally { Pop-Location }
Write-Host '[5/5] Atalho no ambiente de trabalho'
$link = Join-Path $ShortcutDir 'DMGhostPT Clipper.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($link)
if ($shortcut.TargetPath -and $shortcut.TargetPath -ne $exe) {
    $link = Join-Path $ShortcutDir 'DMGhostPT Clipper (Windows 11).lnk'
    $shortcut = $shell.CreateShortcut($link)
    if ($shortcut.TargetPath -and $shortcut.TargetPath -ne $exe) { throw 'Os dois atalhos ja existem com destinos diferentes.' }
}
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $folder
$shortcut.IconLocation = "$exe,0"
$shortcut.Save()
if ($shell.CreateShortcut($link).TargetPath -ne $exe) { throw 'Atalho invalido.' }
Write-Host "OK - $link"
if ($IncludeAI) { . "$PSScriptRoot\modelos.ps1" }
Write-Host 'OBS, Aitum Vertical, OCR ingles e modelos de IA externos requerem configuracao separada.'

