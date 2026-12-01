# Configuração compartilhada das builds WebAssembly do LÖVE 12.
#
# Este arquivo é consumido por tools/build_engine_windows.bat e por
# .github/workflows/build-love12.yml através de `cmake -C <arquivo>`, para que
# flags, gerador e tipo de build não divirjam entre as duas rotas.
#
# Equivale a passar na linha de comando:
#   -DLOVE_JIT=0 -DCMAKE_BUILD_TYPE=Release
#   -DCMAKE_C_FLAGS="-fwasm-exceptions -msimd128 -flto"
#   -DCMAKE_CXX_FLAGS="-fwasm-exceptions -msimd128 -flto"
#   -DCMAKE_EXE_LINKER_FLAGS="-O3 -fwasm-exceptions -msimd128 -flto"

set(LOVE_JIT 0 CACHE STRING "LuaJIT não existe em WebAssembly" FORCE)
set(CMAKE_BUILD_TYPE Release CACHE STRING "Tipo de build" FORCE)
set(CMAKE_C_FLAGS "-fwasm-exceptions -msimd128 -flto" CACHE STRING "Flags de C" FORCE)
set(CMAKE_CXX_FLAGS "-fwasm-exceptions -msimd128 -flto" CACHE STRING "Flags de C++" FORCE)
set(CMAKE_EXE_LINKER_FLAGS "-O3 -fwasm-exceptions -msimd128 -flto" CACHE STRING "Flags de link" FORCE)
