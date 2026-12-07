# Como contribuir / Contributing

**🇧🇷 Português** · [🇺🇸 English](#-english)

Contribuições são bem-vindas: correções, melhorias, traduções e, principalmente, **uma versão para Linux com pacote `.deb`**.

## Fluxo

1. Faça um **fork** do repositório.
2. Crie um branch (`git checkout -b minha-melhoria`).
3. Faça as alterações e teste.
4. Abra um **Pull Request** explicando o que mudou e como testou. O mantenedor revisa e aprova.

## Testar sem câmeras

```bash
GRAVADOR_FAKE=1 python src/gravador_multicamera.py
```
Câmeras e microfone são simulados com padrões de teste do FFmpeg. Funciona em Windows e Linux (Linux precisa do pacote `python3-tk`).

## Versão Linux / `.deb`: por onde começar

O programa foi escrito para Windows, mas a parte específica do sistema está concentrada em poucas funções de `src/gravador_multicamera.py`:

| Função | Windows (hoje) | Linux (a fazer) |
|---|---|---|
| `list_devices()` | `ffmpeg -list_devices true -f dshow` | `/dev/video*` + `v4l2-ctl --list-devices`; áudio via `pactl list sources` |
| `list_video_modes()` | `ffmpeg -f dshow -list_options true` | `ffmpeg -f v4l2 -list_formats all -i /dev/videoN` |
| `video_input_args()` / `audio_input_args()` | `-f dshow -i video=...` | `-f v4l2 -input_format mjpeg -i /dev/videoN`; `-f pulse -i <fonte>` |
| `CameraControls` | DirectShow (IAMVideoProcAmp/IAMCameraControl) | `v4l2-ctl --list-ctrls` / `--set-ctrl` |
| Compressão em hardware | Intel QSV (`h264_qsv`, `mjpeg_qsv`) | VA-API (`h264_vaapi`, `-hwaccel vaapi`) |

Sugestão de organização: um módulo `backend_windows.py` e outro `backend_linux.py`, escolhidos por `sys.platform`. O empacotamento `.deb` fica em `packaging/linux/` (veja o README de lá).

## Estilo

- Python 3.10+, um único arquivo é aceitável, mas novos módulos são bem-vindos.
- Mensagens da interface em português; se quiser, contribua com internacionalização (i18n).
- Este projeto nasceu 100% *vibe coding*: contribuições feitas com IA são bem-vindas, desde que **testadas de verdade** e descritas no PR.

---

## 🇺🇸 English

Contributions are welcome: fixes, improvements, translations and, above all, **a Linux version with a `.deb` package**.

### Workflow

1. **Fork** the repository.
2. Create a branch (`git checkout -b my-improvement`).
3. Make your changes and test them.
4. Open a **Pull Request** describing what changed and how you tested it. The maintainer will review and approve it.

### Testing without cameras

```bash
GRAVADOR_FAKE=1 python src/gravador_multicamera.py
```
Cameras and microphone are simulated with FFmpeg test patterns. Works on Windows and Linux (Linux needs the `python3-tk` package).

### Linux / `.deb` version: where to start

The program targets Windows, but the OS-specific parts live in just a few functions of `src/gravador_multicamera.py`:

| Function | Windows (today) | Linux (to do) |
|---|---|---|
| `list_devices()` | `ffmpeg -list_devices true -f dshow` | `/dev/video*` + `v4l2-ctl --list-devices`; audio via `pactl list sources` |
| `list_video_modes()` | `ffmpeg -f dshow -list_options true` | `ffmpeg -f v4l2 -list_formats all -i /dev/videoN` |
| `video_input_args()` / `audio_input_args()` | `-f dshow -i video=...` | `-f v4l2 -input_format mjpeg -i /dev/videoN`; `-f pulse -i <source>` |
| `CameraControls` | DirectShow (IAMVideoProcAmp/IAMCameraControl) | `v4l2-ctl --list-ctrls` / `--set-ctrl` |
| Hardware compression | Intel QSV (`h264_qsv`, `mjpeg_qsv`) | VA-API (`h264_vaapi`, `-hwaccel vaapi`) |

Suggested structure: a `backend_windows.py` and a `backend_linux.py` module, selected by `sys.platform`. `.deb` packaging goes in `packaging/linux/` (see the README there).

### Style

- Python 3.10+. A single file is fine, but new modules are welcome.
- UI strings are in Portuguese; internationalization (i18n) contributions are welcome.
- This project was born 100% *vibe coded*: AI-assisted contributions are welcome as long as they are **actually tested** and described in the PR.
