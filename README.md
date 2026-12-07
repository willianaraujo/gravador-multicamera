<p align="center">
  <img src="assets/icon.png" width="120" alt="Gravador Multicâmera">
</p>

<h1 align="center">Gravador Multicâmera</h1>

<p align="center">
  <b>🇧🇷 Português</b> · <a href="README.en.md">🇺🇸 English</a>
</p>

<p align="center">
  Grave até <b>4 câmeras USB ao mesmo tempo</b>, cada uma no seu próprio arquivo, todas <b>sincronizadas</b> com o mesmo microfone, num notebook comum, sem travar e sem perder quadros.
</p>

<p align="center">
  <img alt="Windows 10/11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows">
  <img alt="Licença MIT" src="https://img.shields.io/badge/licen%C3%A7a-MIT-green">
  <img alt="100% vibe coding" src="https://img.shields.io/badge/100%25-vibe%20coding-ff69b4">
</p>

---

> [!IMPORTANT]
> **Este projeto é 100% _vibe coding_.** Nenhuma linha de código foi digitada por um programador humano. Todo o programa, o instalador, os scripts de compilação e esta documentação foram escritos por inteligência artificial (**Claude, da Anthropic**), numa conversa com o autor. O papel humano foi descrever o problema, testar cada versão no equipamento real e dizer o que funcionou e o que não funcionou. O código não passou por revisão linha a linha. Use por sua conta e risco, e contribuições são muito bem-vindas.

---

## Sumário

- [Por que este programa existe](#por-que-este-programa-existe)
- [A solução a que chegamos](#a-solução-a-que-chegamos)
- [Resultados medidos](#resultados-medidos)
- [Funcionalidades](#funcionalidades)
- [Instalação](#instalação)
- [Como usar](#como-usar)
- [Dicas de hardware e disco](#dicas-de-hardware-e-disco)
- [Para desenvolvedores](#para-desenvolvedores)
- [Linux / pacote .deb: ajuda bem-vinda](#linux--pacote-deb-ajuda-bem-vinda)
- [Licença](#licença)

---

## Por que este programa existe

A ideia era simples: gravar vídeos com **três câmeras** (duas EMEET SmartCam C960 Ultra e a webcam do notebook), **cada câmera num arquivo separado em 1080p**, todas com o áudio de um **microfone sem fio**, para depois editar alternando entre os ângulos.

O computador disponível era um notebook comum: **Intel Core i5-8365U** (processador de baixo consumo, 15 W) com a placa de vídeo **integrada Intel UHD 620**.

A primeira tentativa foi com o **OBS Studio** e o plugin *Source Record* (que grava cada fonte num arquivo próprio). Mesmo depois de muitos ajustes, as gravações saíam com a **imagem congelando por vários segundos**. O registro do OBS mostrou o motivo: de **90% a 97% dos quadros eram descartados** por sobrecarga, e o plugin chegava a **fechar o OBS** em algumas configurações.

O problema não era falta de capacidade das câmeras nem do disco, e sim **o caminho que o vídeo percorria dentro do OBS**. Para cada câmera, o OBS:

1. **descompacta** no processador o vídeo que a câmera envia (MJPEG);
2. **monta a cena** na placa de vídeo, na taxa de quadros da tela de edição;
3. **compacta de novo** cada câmera separadamente;
4. e ainda grava um **quarto arquivo** com a cena principal.

Para um processador de notebook, isso é trabalho demais ao mesmo tempo.

## A solução a que chegamos

Em vez de "consertar" o OBS, foi feito um programa pequeno que usa o **FFmpeg** para falar direto com as câmeras e não faz nenhum trabalho desnecessário. Quatro ideias resolvem tudo:

### 1. Não mexer no vídeo que já vem pronto (modo "Original")
As câmeras USB já enviam o vídeo **comprimido em MJPEG**. No modo Original, o programa só **copia** esse vídeo para o disco, sem descompactar nem compactar de novo. O processador fica praticamente parado. A desvantagem é o tamanho do arquivo, que fica grande.

### 2. Comprimir na placa de vídeo, e não no processador (modos "H.264 Intel QSV")
Para arquivos menores, o programa usa o **Intel Quick Sync (QSV)**, um circuito dedicado a vídeo que existe nos processadores Intel com vídeo integrado. Há dois modos:
- **"processador decodifica, placa comprime"**: o processador abre o MJPEG e a placa comprime em H.264;
- **"tudo na placa" (o mais leve)**: a placa Intel **abre o MJPEG e comprime em H.264**, e os quadros nem passam pela memória principal. O processador só coordena.

### 3. Sincronia exata entre câmeras e áudio
O FFmpeg abre as câmeras **uma de cada vez**, e cada uma leva 1 a 2 segundos para ligar. Na primeira versão isso deixava o **áudio vários segundos fora de sincronia**. A correção:
- o **microfone é aberto por último** e vira o **relógio de referência** (`-isync`);
- tudo o que foi captado **antes de todos estarem prontos é descartado** (`-ss 0`);
- a tela mostra **PREPARANDO…** e só depois **● GRAVANDO**.

Resultado: **todos os arquivos começam exatamente no mesmo instante**.

### 4. Identificar câmeras iguais
As duas EMEET aparecem no Windows **com o mesmo nome**. O programa as diferencia pelo endereço da porta USB (mostrado como um "ID"), **lembra qual câmera está em qual posição** e **mostra a imagem ao vivo** para você conferir. Se você trocar uma câmera de porta, ele avisa.

## Resultados medidos

Notebook i5-8365U + UHD 620, gravando ao mesmo tempo 2 câmeras em 1080p a 60 fps e 1 webcam em 720p a 30 fps, durante 1 minuto:

| Modo | Uso médio do processador | Tamanho (3 câmeras, 1 min) | Quadros perdidos |
|---|---|---|---|
| OBS Studio + Source Record | sobrecarregado | — | **90–97%** |
| **Original** (cópia do MJPEG) | muito baixo | 2,4 GB | nenhum |
| **H.264 QSV**, processador decodifica | 68% (picos de 90%) | 488 MB | nenhum |
| **H.264 QSV, tudo na placa** | **18%** (picos de 35%) | 482 MB | nenhum |

## Funcionalidades

- 🎥 **Até 4 câmeras** simultâneas, cada uma num arquivo próprio, com nome escolhido por você (ex.: `Frontal - parte 001.mkv`).
- 🔊 **Áudio do mesmo microfone** em todos os vídeos, num **MP3 separado** ou nos dois.
- ⏱️ **Sincronia automática** entre câmeras e áudio, com a etapa **PREPARANDO → GRAVANDO**.
- ⚙️ **Três modos de gravação**: Original (MJPEG), H.264 QSV e H.264 QSV "tudo na placa".
- 📁 **Uma pasta por gravação**, com data e hora, e um `sessao.json` com os detalhes.
- ✂️ **Divisão automática** dos arquivos a cada *X minutos* ou *X MB*. O tamanho é aprendido com as suas câmeras.
- 🖼️ **Prévia ao vivo** de cada câmera, antes e durante a gravação.
- 🎚️ **Ajustes de imagem** (brilho, contraste, saturação, balanço de branco, exposição, foco…) com controles deslizantes, além do **painel completo do driver**.
- 💾 **Ambientes**: guarde os ajustes de todas as câmeras com um nome (ex.: "Escritório – manhã") e reaplique com um clique.
- 🗜️ **Compactar sessão** em MP4 (H.264) depois de gravar, opcionalmente de forma automática. Os originais só são apagados depois de o programa conferir o MP4.
- 📊 **Monitoramento**: espaço livre no disco, horas restantes, tamanho de cada arquivo em tempo real, aviso de câmera sem dados e uso do processador.
- 🧾 **Registro** detalhado em `%APPDATA%\GravadorMulticamera\gravador.log` para diagnóstico.

## Instalação

1. Baixe o instalador **`GravadorMulticamera-Setup-x.y.z.exe`** na pasta [`distribuicao/`](distribuicao/) ou na página de [**Releases**](https://github.com/willianaraujo/gravador-multicamera/releases/latest).
2. Execute e siga as telas. O instalador:
   - instala o programa em **`C:\Program Files\Gravador Multicamera`** (a pasta "Arquivos de Programas");
   - instala junto o **FFmpeg** (os "codecs") na subpasta `ffmpeg\`, na **versão estável mais recente** no momento da compilação;
   - cria atalhos no Menu Iniciar e, se você quiser, na Área de Trabalho;
   - pode ser removido em *Configurações → Aplicativos*, como qualquer programa.

**Requisitos**
- Windows 10 ou 11, 64 bits.
- Para os modos **H.264 Intel QSV**: processador Intel com vídeo integrado (6ª geração ou mais nova) e **driver de vídeo Intel atualizado**. Sem isso, use o modo Original, que funciona em qualquer computador.

> O Windows pode mostrar o aviso "O Windows protegeu o computador" porque o instalador não tem assinatura digital paga. Clique em **Mais informações → Executar assim mesmo**.

## Como usar

1. **Feche o OBS, o Teams, o Zoom e qualquer outro programa** que use as câmeras. Uma câmera só pode estar aberta num programa por vez.
2. Em cada quadro (Câmera 1 a 4), marque **Usar**, dê um **nome** (é o nome do arquivo), escolha a **câmera** pela imagem e a **resolução/FPS**.
3. Escolha o **microfone** e onde salvar.
4. Escolha **Gravar como**:
   - **Original**: o processador quase não trabalha, mas os arquivos são enormes;
   - **QSV tudo na placa**: arquivos ~5× menores, com processador baixo (se o seu computador suportar).
5. Clique em **INICIAR GRAVAÇÃO**, espere **PREPARANDO…** virar **● GRAVANDO** e só então comece a falar.
6. Clique em **PARAR GRAVAÇÃO**. Os arquivos ficam na pasta da sessão.

**Dica de edição:** com o áudio dentro de cada vídeo, os editores (DaVinci Resolve, Premiere, CapCut…) **sincronizam as câmeras automaticamente pela forma de onda** do som.

## Dicas de hardware e disco

- **O vídeo é gravado em tempo real** direto no disco; o arquivo cresce durante a gravação.
- **Taxa de escrita** com 2 câmeras 1080p + 1 webcam 720p:
  - modo Original: ~21 MB/s a 30 fps, ~37 MB/s a 60 fps;
  - modo QSV: ~8 MB/s.
- **HD externo USB 3.0 (até mesmo de 7200 rpm)** aguenta com folga, já que grava a 100–150 MB/s. Formate em **NTFS ou exFAT**: FAT32 não aceita arquivos acima de 4 GB, e o programa avisa se encontrar esse caso.
- Ligue as câmeras em **portas USB diferentes** e evite hubs. Câmeras demais na mesma controladora USB podem não ter banda suficiente.
- **30 fps** gera metade do volume de dados de 60 fps e costuma bastar para vídeo de pessoa falando.

## Para desenvolvedores

### Estrutura

```
src/gravador_multicamera.py      Programa (Python 3 + Tkinter, um único arquivo)
installer/gravador-multicamera.iss  Instalador (Inno Setup 6)
installer/fetch_ffmpeg.ps1       Baixa o FFmpeg estável mais recente (BtbN/FFmpeg-Builds)
installer/build_windows.ps1      Compila tudo localmente (exe + instalador)
.github/workflows/build-windows.yml  Compilação automática no GitHub Actions
distribuicao/                    Instalador pronto para o público
packaging/linux/                 Espaço para o empacotamento Linux (.deb) — contribua!
```

### Rodar a partir do código-fonte (Windows)

```powershell
pip install -r requirements.txt
# coloque o FFmpeg no PATH ou em src\ffmpeg\bin\
python src\gravador_multicamera.py
```

### Compilar o executável e o instalador

```powershell
winget install JRSoftware.InnoSetup
powershell -ExecutionPolicy Bypass -File installer\build_windows.ps1
# resultado: out\GravadorMulticamera-Setup-<versão>.exe
```

Ou deixe o **GitHub Actions** fazer isso: cada *push* compila e testa. Uma *tag* `vX.Y.Z`, ou a execução manual do workflow, publica a Release e atualiza a pasta `distribuicao/`.

### Por que o FFmpeg não é um submódulo Git?
Um submódulo traria o **código-fonte** do FFmpeg, que precisaria ser compilado com dezenas de bibliotecas. O que o instalador precisa são os **binários prontos**, e eles são publicados como *assets* de release pelo projeto [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds). Por isso o script `fetch_ffmpeg.ps1` **consulta a API do GitHub a cada compilação e baixa a versão estável mais recente**. Na prática, é o mesmo efeito de um submódulo sempre atualizado, só que com binários. A compilação confere se o FFmpeg baixado tem tudo de que o programa precisa (`dshow`, `h264_qsv`, `mjpeg_qsv`, `libmp3lame`, `-isync`) e falha se faltar algo.

### Modo de teste sem câmeras
Defina `GRAVADOR_FAKE=1` para usar câmeras e microfone simulados (padrões de teste do FFmpeg). Funciona inclusive em Linux e serve para desenvolver a interface sem hardware.

## Linux / pacote .deb: ajuda bem-vinda

Hoje o programa é **somente para Windows**: a captura usa DirectShow (`dshow`) e os ajustes de imagem usam interfaces COM do Windows. Uma versão para **Ubuntu/Debian** é muito bem-vinda:

1. Faça um **fork** do repositório.
2. Implemente a captura via **V4L2** (`-f v4l2`) e o áudio via **PulseAudio/ALSA**, os ajustes via `v4l2-ctl` e o empacotamento **`.deb`** em `packaging/linux/`.
3. Abra um **Pull Request**. O mantenedor revisa e aprova.

Veja [`CONTRIBUTING.md`](CONTRIBUTING.md) e [`packaging/linux/README.md`](packaging/linux/README.md).

## Licença

- O **Gravador Multicâmera** é distribuído sob a licença **MIT** (veja [`LICENSE`](LICENSE)).
- O instalador inclui o **FFmpeg**, um programa separado distribuído sob a **GPL v3**, compilado pelo projeto BtbN/FFmpeg-Builds. Código-fonte: <https://github.com/FFmpeg/FFmpeg>. Detalhes em [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

---

<p align="center"><sub>Feito com 🤖 <b>100% vibe coding</b>: escrito por Claude (Anthropic), testado e dirigido por um humano.</sub></p>
