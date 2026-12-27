@echo off
setlocal
cd /d "%~dp0" || exit /b 1
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1" -IncludeAI
if errorlevel 1 (
  echo Falha na instalacao. Consulta a mensagem acima.
  pause
  exit /b 1
)
echo Instalacao verificada. Abre o atalho DMGhostPT Clipper.
pause

