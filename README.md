# MacroAutomacao

Programa de macro de código aberto para repetição de ações no Windows.

**[Baixar o programa pronto (.exe)](https://github.com/murylosilvalopes22-cell/MacroAutomacao/releases/latest)**

## O que faz

- Grava cliques, cliques longos, arrastos, textos digitados e atalhos de teclado.
- Reconhece cada botão pela imagem, pelo contorno das letras e pela cor.
- Espera o botão aparecer, pula o passo ou para tudo, como você escolher em cada passo.
- Modo ensaio: mostra onde clicaria, sem clicar nem digitar.
- Criador: desenhe um macro com blocos que enxergam a tela, por cor ou por imagem, e seguem um alvo.
- Agendamento, fotos das falhas, Desfazer e atualização automática.

Atalhos padrão: **F8** grava, **F9** repete, **ESC** para.

> O que você digita durante a gravação fica legível no arquivo da gravação, e os passos guardam
> pedaços da tela. Não grave senhas e veja o conteúdo antes de compartilhar uma gravação.

## Rodar pelo código

Precisa do Windows 10 ou 11, do Python 3.10 ou mais novo e do Microsoft Edge WebView2 Runtime.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python smart_macro.py
```

Ou dê dois cliques em `Iniciar_SmartMacro.bat`, que faz isso sozinho. Se não houver Python no
computador, ele instala pelo winget.

Para gerar o `.exe`:

```powershell
.venv\Scripts\pip install pyinstaller
.venv\Scripts\pyinstaller MacroAutomacao.spec
```

## Arquivos principais

| Arquivo | Para que serve |
| --- | --- |
| `smart_macro.py` | Programa principal: gravação, repetição e edição dos passos |
| `vision_engine.py` | Captura da tela e reconhecimento dos botões |
| `keyboard_input.py` | Passos de teclado |
| `creator.py`, `creator_*.py` | Criador: macros desenhados em blocos |
| `record_bar.py` | Barrinha no topo da tela com o andamento e o botão Parar |
| `auto_updater.py` | Atualização pelo GitHub, com conferência do arquivo baixado |
| `ui/` | Interface (HTML, CSS e JavaScript) |

## Licença

[MIT](LICENSE)
