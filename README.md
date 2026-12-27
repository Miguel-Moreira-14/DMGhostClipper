# DMGhostPT Clipper | Recuperação de 27-12-2026

Este ramo preserva três versões para recuperação do código. Não executar os instaladores na raiz deste arquivo. Não é uma distribuição pronta a instalar.

## Onde continuar

- Projectos/DMGhostClipper-QwenPoC contém o trabalho local baseado em 1b23ba8, incluindo alterações por guardar no Git, código do editor, HUD e testes. Dentro de experiments/qwen3vl/realtime_observer, clip_highlights.py contém a seleção e aprendizagem, test_clip_highlights.py contém os testes e clip_editor.py liga os botões. Este código fica disponível para integração futura.
- Projectos/DMGhostClipper contém a versão base 36e63ca. Manter as duas pastas de Projectos lado a lado para preservar a resolução das dependências de voz e recorte.
- Apps/DMGhostClipper contém o ramo install/clean-windows-setup em 3f27f64, o ícone e o lançador do Observer. O launcher.cs foi tornado relativo à pasta de execução para remover a referência ao perfil anterior.
- correcao-3f27f64.patch é opcional e separado. Atualiza o teste de recorte vertical em Apps/DMGhostClipper. O instalador original clona o ramo de instalação, não esta cópia de recuperação. A instalação de raiz continua por validar.

## Após a formatação

Descarregar o ZIP deste ramo privado com a conta GitHub autorizada e extrair para uma pasta com caminho curto. Conferir os ficheiros com o comando seguinte no PowerShell aberto na raiz extraída.

~~~powershell
Get-Content .\SHA256.txt | ForEach-Object {
  $expected,$file = $_ -split '  ',2
  if ((Get-FileHash -LiteralPath $file -Algorithm SHA256 -ErrorAction Stop).Hash -ne $expected) { throw "Falha em $file" }
}
'OK'
~~~

Para reconstruir, usar Python 3.12 com os ficheiros de requisitos de cada versão, FFmpeg e FFprobe. O lançador do Clipper usa o ambiente .venv do Observer. A implementação atual de recorte e legendas também procura o ambiente .venv de Projectos/DMGhostClipper. Os ficheiros .cs e os ícones permitem reconstruir os lançadores. O script create-clipper-shortcut.ps1 do editor compila o seu lançador e cria o atalho.

Este arquivo só preserva código, recursos da aplicação, documentação, exemplos e testes. Não inclui vídeos, modelos, credenciais, executáveis compilados, preferências aprendidas, configurações privadas, bases de dados, ambientes virtuais ou os próprios projetos de vídeo.
