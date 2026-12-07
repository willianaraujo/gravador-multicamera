# Componentes de terceiros / Third-party components

O instalador do Gravador Multicâmera inclui os componentes abaixo. Cada um mantém a sua própria licença.
The Gravador Multicâmera installer bundles the components below. Each keeps its own license.

| Componente / Component | Uso / Purpose | Licença / License | Fonte / Source |
|---|---|---|---|
| **FFmpeg** (build `win64-gpl-shared` de BtbN/FFmpeg-Builds) | Captura, compressão e conversão de vídeo/áudio · capture, compression and conversion | GPL v3 | <https://github.com/FFmpeg/FFmpeg> · <https://github.com/BtbN/FFmpeg-Builds> |
| **Python** (empacotado pelo PyInstaller / bundled by PyInstaller) | Ambiente de execução · runtime | PSF License | <https://www.python.org> |
| **Tcl/Tk** | Interface gráfica · GUI | BSD-style | <https://www.tcl.tk> |
| **Pillow** | Exibição das prévias · preview rendering | MIT-CMU (HPND) | <https://github.com/python-pillow/Pillow> |
| **comtypes** | Ajustes de imagem via DirectShow · image controls through DirectShow | MIT | <https://github.com/enthought/comtypes> |
| **PyInstaller** (bootloader) | Geração do executável · executable build | GPL 2 com exceção / with bootloader exception | <https://github.com/pyinstaller/pyinstaller> |

## FFmpeg

O FFmpeg é um programa **separado**: o Gravador Multicâmera apenas o executa como processo externo, sem vinculá-lo ao próprio código. O build incluído é o publicado pelo projeto BtbN/FFmpeg-Builds e é distribuído sob a **GNU General Public License v3**. O texto da licença acompanha a instalação em `ffmpeg\LICENSE.txt`, e o arquivo `ffmpeg\FFMPEG_BUILD.txt` informa a versão exata incluída. O código-fonte correspondente está disponível em <https://github.com/FFmpeg/FFmpeg>, e as receitas de compilação em <https://github.com/BtbN/FFmpeg-Builds>.

FFmpeg is a **separate** program: Gravador Multicâmera only runs it as an external process and does not link it into its own code. The bundled build is the one published by the BtbN/FFmpeg-Builds project and is distributed under the **GNU General Public License v3**. The license text ships with the installation in `ffmpeg\LICENSE.txt`, and `ffmpeg\FFMPEG_BUILD.txt` records the exact version included. The corresponding source code is available at <https://github.com/FFmpeg/FFmpeg>, and the build recipes at <https://github.com/BtbN/FFmpeg-Builds>.

*FFmpeg is a trademark of Fabrice Bellard, originator of the FFmpeg project. Intel and Quick Sync are trademarks of Intel Corporation. EMEET is a trademark of its respective owner. This project is not affiliated with any of them.*
