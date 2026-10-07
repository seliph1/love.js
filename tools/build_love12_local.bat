@echo off
setlocal

echo =====================================================================
echo  LOVE 12 WebAssembly Builder (100%% Oficial: megasource + love2d)
echo =====================================================================

:: 1. Definir caminhos base
set "ROOT_DIR=%~dp0.."
set "EMSDK_DIR=C:\Users\Gabriel\Documents\GitHub\emsdk"
set "BUILD_DIR=%ROOT_DIR%\build_love12"
set "MEGASOURCE_DIR=%BUILD_DIR%\megasource"
set "PATCH_MEGASOURCE=%ROOT_DIR%\tools\patches\megasource-web.patch"
set "PATCH_LOVE=%ROOT_DIR%\tools\patches\love-web-12.patch"
set "ENGINES_DIR=%ROOT_DIR%\engines\12.0"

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
    echo [2/6] Clonando repositorio oficial love2d/megasource main
    git clone https://github.com/love2d/megasource.git "%MEGASOURCE_DIR%"
) else (
    echo [2/6] megasource ja existe. Atualizando
    cd /d "%MEGASOURCE_DIR%"
    git reset --hard
    git pull origin main
)

:: 4. Aplicar patch web no megasource oficial
cd /d "%MEGASOURCE_DIR%"
echo [3/6] Aplicando adaptacoes WebAssembly no megasource
git apply --reject --whitespace=fix "%PATCH_MEGASOURCE%" 2>nul

:: 5. Baixar ou atualizar o LÖVE upstream oficial em libs/love
if not exist "%MEGASOURCE_DIR%\libs\love" (
    echo [4/6] Clonando repositorio oficial love2d/love upstream main
    git clone https://github.com/love2d/love.git "%MEGASOURCE_DIR%\libs\love"
)

cd /d "%MEGASOURCE_DIR%\libs\love"
echo [4/6] Atualizando love2d/love oficial para o commit mais recente
git reset --hard
git checkout main
git pull origin main

:: 6. Aplicar o patch WebAssembly no LÖVE
echo [5/6] Aplicando patch WebAssembly no love2d/love
git apply --reject --whitespace=fix "%PATCH_LOVE%" 2>nul

:: 7. Compilar com CMake e Ninja
echo [6/6] Compilando LÖVE 12 WebAssembly com emcmake + Ninja...
if not exist "%BUILD_DIR%\cmake_out" mkdir "%BUILD_DIR%\cmake_out"
cd /d "%BUILD_DIR%\cmake_out"

call emcmake cmake "%MEGASOURCE_DIR%" -G "Ninja" -DLOVE_JIT=0 -DCMAKE_BUILD_TYPE=Release
if %errorlevel% neq 0 (
    echo [ERRO] Falha na configuracao do CMake!
    exit /b 1
)

call ninja love
if %errorlevel% neq 0 (
    echo [ERRO] Falha na compilacao com Ninja!
    exit /b 1
)

:: 8. Copiar artefatos gerados
if not exist "%ENGINES_DIR%" mkdir "%ENGINES_DIR%"
echo Copiando love.js e love.wasm para %ENGINES_DIR%...
copy /y "%BUILD_DIR%\cmake_out\love\love.js" "%ENGINES_DIR%\love.js"
copy /y "%BUILD_DIR%\cmake_out\love\love.wasm" "%ENGINES_DIR%\love.wasm"

echo =====================================================================
echo  Sucesso! Binarios 100%% compilados direto do upstream em engines/12.0
echo =====================================================================
