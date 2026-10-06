# Guia: Como Compilar o LÖVE 12.0 para Web (WebAssembly) do Zero

Este documento explica detalhadamente o passo a passo para compilar o código-fonte C++ do **LÖVE 12.0** para **WebAssembly (`.wasm` e `.js`)** no Windows.

---

## 1. Por que não é possível usar apenas o GCC/MSYS2 puro?

Compiladores padrão como o MinGW/GCC do MSYS2 geram código de máquina nativo para a arquitetura x86_64 do Windows (`.exe` e `.dll`).

Para rodar dentro de um navegador web, todo o código C++ do motor e de suas bibliotecas dependentes (SDL3, Lua, Vorbis, FreeType, etc.) precisa ser cross-compilado para **WebAssembly bytecode (`.wasm`)** com ligações em JavaScript (`.js`). A ferramenta padrão da indústria para isso é o **Emscripten SDK (`emsdk`)**, que utiliza o Clang/LLVM com o backend WebAssembly.

---

## 2. Pré-requisitos de Software

No seu Windows, você precisará de:

1. **Python 3.10+** (já instalado no seu sistema).
2. **Git** (já instalado no seu sistema).
3. **MSYS2** (localizado em `C:\msys64`).
4. **CMake** e **Make**.
5. **Emscripten SDK (emsdk)**.

---

## 3. Passo a Passo da Instalação e Preparação

### Passo 3.1: Instalar CMake e Make no MSYS2
Abra o terminal **MSYS2 MINGW64** (`C:\msys64\mingw64.exe`) e execute:

```bash
pacman -S mingw-w64-x86_64-cmake make
```

Adicione o binário do CMake/Make nas variáveis de ambiente do Windows ou use o próprio terminal do MSYS2.

---

### Passo 3.2: Baixar e Ativar o Emscripten SDK (`emsdk`)

Crie uma pasta para suas ferramentas (por exemplo, `C:\dev\emsdk`):

```cmd
git clone https://github.com/emscripten-core/emsdk.git C:\dev\emsdk
cd C:\dev\emsdk

:: Instalar a versão utilizada para o LÖVE 12.0
emsdk.bat install 4.0.10
emsdk.bat activate 4.0.10
```

> **Dica:** Sempre que for compilar, você precisa carregar o ambiente do Emscripten executando no prompt:
> ```cmd
> C:\dev\emsdk\emsdk_env.bat
> ```
> Isso disponibilizará os comandos `emcc`, `emcmake` e `emmake`.

---

### Passo 3.3: Baixar o Código-fonte do LÖVE 12 e Dependências (Megasource-Web)

O LÖVE depende de dezenas de bibliotecas em C/C++ (SDL3, FreeType, Lua 5.1, libogg, libvorbis, etc.). Para WebAssembly, a versão 12.0 utiliza um repositório chamado **megasource-web**, que já contém todas essas bibliotecas pré-configuradas com o backend experimental do SDL3 para Emscripten:

```cmd
cd C:\dev
git clone https://github.com/rozenmad/megasource-web
cd megasource-web

:: Clonar o código-fonte do LÖVE adaptado para web dentro de libs/love
git clone https://github.com/rozenmad/love-web libs/love
```

---

## 4. O Script de Compilação (`build_lovejs.bat`)

Dentro da pasta onde você quer realizar a compilação, crie um arquivo chamado `build_lovejs.bat`:

```bat
@echo off
mkdir build
mkdir build\compat

:: 1. Ativa o ambiente do Emscripten (ajuste para seu caminho real)
call C:\dev\emsdk\emsdk_env.bat

echo Compilando versao de compatibilidade do LOVE 12.0...
cd build\compat

:: 2. Configura o projeto com CMake usando as ferramentas do Emscripten
:: Desativamos o JIT (-DLOVE_JIT=0) porque WebAssembly roda apenas interpretador Lua padrao
emcmake cmake C:\dev\megasource-web -G "Unix Makefiles" -DLOVE_JIT=0 -DCMAKE_BUILD_TYPE=Release

:: 3. Executa a compilacao em paralelo (ex: 6 nucleos)
emmake make -j 6

:: 4. Copia os binarios finais gerados
copy "love\love.js*" ..\..\compat\
copy "love\love.wasm" ..\..\compat\

echo Compilacao concluida com sucesso!
pause
```

---

## 5. Arquivos Finais Gerados

Ao término do comando `make`, a pasta de saída conterá:

- **`love.wasm`**: O executável compilado do LÖVE 12.0 em formato binário WebAssembly.
- **`love.js`**: O código gerado pelo Emscripten responsável por carregar o `.wasm`, conectar as chamadas de áudio WebAudio, WebGL (OpenGL ES 3.0), eventos de teclado/mouse e sistema de arquivos virtual (MEMFS).

Esses dois arquivos são exatamente o motor LÖVE 12 que é incorporado na página web.

---

## 6. Como Rodar a Versão Pré-Compilada Criada Agora

Já geramos para você o pacote completo do **Harvest Moon** com o **LÖVE 12.0** na pasta:
`c:\Users\Gabriel\Documents\GitHub\love.js\harvestmoon_web`

Para testar no seu navegador:

1. Abra o terminal na pasta gerada:
   ```powershell
   cd c:\Users\Gabriel\Documents\GitHub\love.js\harvestmoon_web
   ```
2. Inicie o servidor local:
   ```powershell
   python -m http.server 8080
   ```
3. Abra no navegador:
   `http://localhost:8080`
