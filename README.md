# DMGhostPT Clipper para Windows 11 x64

## Instalação a partir da conta GitHub
1. Inicia sessão na conta com acesso ao repositório privado e [descarrega o ZIP deste ramo](https://github.com/Miguel-Moreira-14/DMGhostClipper/archive/refs/heads/install/clipper-windows11.zip).
2. Usa **Extrair tudo** para uma pasta curta. Não abras o instalador dentro do ZIP.
3. Executa **INSTALAR_DMGHOST_CLIPPER.bat** ou **INSTALAR_COM_LEGENDAS_E_RECORTE.bat**. A segunda opção também instala o Clipper completo e verifica os modelos Whisper Base e Selfie Segmentation. A ligação à Internet é necessária durante a instalação.
4. Abre o atalho **DMGhostPT Clipper**. Na janela **Ligar ao OBS** podes entrar diretamente em **Editor de vídeo** sem iniciar uma captura.

O instalador procura Python 3.12 x64 com Tk e, quando ausente, instala a versão 3.12.10 para o utilizador. Obtém FFmpeg e FFprobe para uso privado do Clipper, instala dependências isoladas, compila o lançador e testa a abertura e a exportação de um pequeno vídeo sintético. Se o Windows exigir o runtime Visual C++ para as bibliotecas de IA, instala a [versão x64 da Microsoft](https://aka.ms/vs/17/release/vc_redist.x64.exe) e repete a segunda opção.

O código de aplicação é a versão nativa de Projectos/DMGhostClipper-QwenPoC do [arquivo de recuperação](https://github.com/Miguel-Moreira-14/DMGhostClipper/tree/recuperacao/clipper-2026-12-27), com o lançador adaptado ao FFmpeg privado. As versões web e do Observer alternativo continuam no arquivo. Este instalador é independente do ramo install/clean-windows-setup.

## Componentes externos
Para observar o jogo, configura o OBS Studio, WebSocket local, fontes, gravações e Aitum Vertical. Para análise de imagens com Qwen, instala o Ollama e obtém o modelo qwen3-vl:4b-instruct. Para OCR, disponibiliza o reconhecimento de texto em inglês no Windows. Estes componentes, os drivers e os dados pessoais ficam fora da instalação.

## Manutenção
Para reinstalar, fecha o Clipper e volta a executar o instalador. A aplicação fica em %LOCALAPPDATA%\DMGhostPT\Clipper e a configuração em %APPDATA%\DMGhostClipperObserver. O instalador preserva as configurações existentes. As preferências de edição e os modelos ocupam pastas separadas do código que é copiado. A instalação não restaura vídeos, credenciais, projetos ou preferências de antes da formatação.

Para testes, o parâmetro -TestAll de instalar.ps1 executa também a suite. -Isolated requer Python 3.12 instalado e redireciona o atalho e o perfil para uma raiz de teste indicada com -Root. Uma instalação isolada num PC já configurado não valida uma reinstalação de raiz.
