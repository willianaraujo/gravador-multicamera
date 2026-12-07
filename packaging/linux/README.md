# Empacotamento Linux (.deb) / Linux packaging (.deb)

**🇧🇷** Ainda não existe versão Linux, e esta pasta está reservada para ela. Se você quiser criar o pacote `.deb` para Ubuntu/Debian, **fique à vontade**: faça um fork, implemente e abra um Pull Request. O mantenedor revisa e aprova. O guia técnico (o que trocar de DirectShow para V4L2/PulseAudio/VA-API) está em [`CONTRIBUTING.md`](../../CONTRIBUTING.md).

Sugestão de conteúdo desta pasta:
- `build_deb.sh`: monta o pacote com `dpkg-deb` (ou use `fpm`/`debhelper`);
- `gravador-multicamera.desktop`: atalho no menu de aplicativos;
- dependências: `python3`, `python3-tk`, `python3-pil`, `ffmpeg`, `v4l-utils`, `pulseaudio-utils`.

**🇺🇸** There is no Linux version yet, and this folder is reserved for it. If you'd like to build the `.deb` package for Ubuntu/Debian, **go for it**: fork the repository, implement it and open a Pull Request. The maintainer will review and approve it. The technical guide (what to swap from DirectShow to V4L2/PulseAudio/VA-API) is in [`CONTRIBUTING.md`](../../CONTRIBUTING.md#-english).

Suggested contents for this folder:
- `build_deb.sh`: builds the package with `dpkg-deb` (or use `fpm`/`debhelper`);
- `gravador-multicamera.desktop`: application-menu launcher;
- dependencies: `python3`, `python3-tk`, `python3-pil`, `ffmpeg`, `v4l-utils`, `pulseaudio-utils`.
