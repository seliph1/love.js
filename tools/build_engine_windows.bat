@echo off
setlocal

echo =====================================================================
echo  LOVE 12 WebAssembly Builder (100%% Oficial: megasource + love2d)
echo =====================================================================

:: 1. Definir caminhos base
set "ROOT_DIR=%~dp0.."
if not defined EMSDK_DIR set "EMSDK_DIR=%USERPROFILE%\Documents\GitHub\emsdk"
set "BUILD_DIR=%ROOT_DIR%\build_love12"
set "MEGASOURCE_DIR=%BUILD_DIR%\megasource"
set "PATCH_MEGASOURCE=%ROOT_DIR%\tools\patches\megasource-web.patch"
set "PATCH_LOVE=%ROOT_DIR%\tools\patches\love-web-12.patch"
set "TEST_ENGINE_DIR=%ROOT_DIR%\engines\12.0-dev"

:: 2. Ativar EMSDK
if not exist "%EMSDK_DIR%\emsdk_env.bat" (
    echo [ERRO] emsdk nao encontrado em %EMSDK_DIR%
    exit /b 1
)
set EMSDK_QUIET=1
call "%EMSDK_DIR%\emsdk_env.bat"

:: 3. Clonar ou atualizar o megasource oficial (love2d/megasource)
if not exist "%BUILD_DIR%" mkdir "%BUILD_DIR%"
cd /d "%BUILD_DIR%"

if not exist "%MEGASOURCE_DIR%" (
    echo [2/7] Clonando repositorio oficial love2d/megasource main
    git clone https://github.com/love2d/megasource.git "%MEGASOURCE_DIR%"
) else (
    echo [2/7] megasource ja existe. Atualizando
    cd /d "%MEGASOURCE_DIR%"
    git reset --hard
    git clean -fd
    git pull origin main
)

:: 4. Aplicar patch web no megasource oficial
cd /d "%MEGASOURCE_DIR%"
echo [3/7] Aplicando adaptacoes WebAssembly no megasource
git apply --whitespace=fix "%PATCH_MEGASOURCE%"
if %errorlevel% neq 0 (
    echo [ERRO] Falha ao aplicar patch no megasource!
    exit /b 1
)

:: 5. Baixar ou atualizar o LÖVE upstream oficial em libs/love
if not exist "%MEGASOURCE_DIR%\libs\love" (
    echo [4/7] Clonando repositorio oficial love2d/love upstream main
    git clone https://github.com/love2d/love.git "%MEGASOURCE_DIR%\libs\love"
)

cd /d "%MEGASOURCE_DIR%\libs\love"
echo [4/7] Atualizando love2d/love oficial para o commit mais recente
git reset --hard
git clean -fd
git checkout main
git pull origin main

:: 6. Aplicar o patch WebAssembly no LÖVE
echo [5/7] Aplicando patch WebAssembly no love2d/love
git apply --whitespace=fix "%PATCH_LOVE%"
if %errorlevel% neq 0 (
    echo [ERRO] Falha ao aplicar patch no love2d/love!
    exit /b 1
)

:: 7. Compilar com CMake e Ninja
echo [6/7] Compilando LÖVE 12 WebAssembly com emcmake + Ninja...
if not exist "%BUILD_DIR%\cmake_out" mkdir "%BUILD_DIR%\cmake_out"
cd /d "%BUILD_DIR%\cmake_out"

call emcmake cmake "%MEGASOURCE_DIR%" -G "Ninja" -C "%ROOT_DIR%\tools\build-cache.cmake"
if %errorlevel% neq 0 (
    echo [ERRO] Falha na configuracao do CMake!
    exit /b 1
)

call ninja love
if %errorlevel% neq 0 (
    echo [ERRO] Falha na compilacao com Ninja!
    exit /b 1
)

:: 8. Pos-processamento do runtime JavaScript (getWasmTableEntry null-guard + keypress)
echo [7/7] Pos-processando love.js para estabilidade de WebAssembly e teclado...
call node "%ROOT_DIR%\tools\postprocess_love_js.js" "%BUILD_DIR%\cmake_out\love\love.js"
if %errorlevel% neq 0 (
    echo [ERRO] Falha no pos-processamento do love.js!
    exit /b 1
)

:: 9. Copiar artefatos gerados (sempre para o canal de desenvolvimento)
echo Copiando artefatos compilados para engines/12.0-dev...
copy /y "%BUILD_DIR%\cmake_out\love\love.js" "%BUILD_DIR%\love.js"
copy /y "%BUILD_DIR%\cmake_out\love\love.wasm" "%BUILD_DIR%\love.wasm"

if not exist "%TEST_ENGINE_DIR%" mkdir "%TEST_ENGINE_DIR%"
copy /y "%BUILD_DIR%\cmake_out\love\love.js" "%TEST_ENGINE_DIR%\love.js"
copy /y "%BUILD_DIR%\cmake_out\love\love.wasm" "%TEST_ENGINE_DIR%\love.wasm"

echo Registrando proveniencia da build...
call node "%ROOT_DIR%\tools\write_build_info.js" "%TEST_ENGINE_DIR%" --megasource "%MEGASOURCE_DIR%" --love "%MEGASOURCE_DIR%\libs\love"
if %errorlevel% neq 0 (
    echo [ERRO] Falha ao registrar proveniencia da build!
    exit /b 1
)

:: 10. Producao (engines/12.0) nunca e alterada automaticamente.
::     Depois de validar, promova explicitamente:
::       python "%ROOT_DIR%\tools\promote_engine.py"

echo =====================================================================
echo  Sucesso! Binarios prontos em build_love12/ e engines/12.0-dev/
echo  Para testar sem alterar a producao:
echo  http://localhost:8000/player.html?v=12.0-dev^&g=games/ts2d.love
echo.
echo  Para promover a build validada para producao (engines/12.0):
echo    python tools\promote_engine.py
echo =====================================================================
