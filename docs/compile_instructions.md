# Building LÖVE 12 for the Web (WebAssembly)

This guide produces the `love.js` + `love.wasm` engine pair used by
`engines/12.0/`. It describes the two automated paths in this repository:

- Windows: `tools/build_engine_windows.bat`
- CI: `.github/workflows/build-love12.yml`

> `engines/11.5/` ships prebuilt and is **not** produced by this pipeline; this
> guide covers LÖVE 12 only.

## 1. Why Emscripten instead of MSYS2/GCC

A normal MinGW/GCC toolchain emits native x86-64 Windows binaries. The browser
needs WebAssembly bytecode plus an Emscripten JavaScript runtime that wires up
SDL3, WebGL, WebAudio, input and the virtual filesystem. Emscripten (Clang/LLVM
with the wasm backend) is the supported toolchain here.

## 2. Prerequisites

| Tool | Version / notes |
| --- | --- |
| Python | 3.8+ (runs `server.py` and `tools/promote_engine.py`) |
| Git | any recent |
| Emscripten SDK | **4.0.10** (the version pinned in CI) |
| CMake | 3.20+ |
| Ninja | any (the build uses the Ninja generator) |
| Node.js | 18+ — needed by `tools/postprocess_love_js.js` and `tools/write_build_info.js` |

MSYS2 is optional; it is only a convenient way to obtain `cmake` and `ninja` on
Windows.

## 3. One-time setup

### 3.1 Emscripten SDK

```cmd
git clone https://github.com/emscripten-core/emsdk.git "%USERPROFILE%\Documents\GitHub\emsdk"
cd "%USERPROFILE%\Documents\GitHub\emsdk"
emsdk.bat install 4.0.10
emsdk.bat activate 4.0.10
```

`tools\build_engine_windows.bat` looks for `emsdk_env.bat` in
`%USERPROFILE%\Documents\GitHub\emsdk` by default. If your SDK lives
elsewhere, set `EMSDK_DIR` before running it:

```cmd
set EMSDK_DIR=C:\dev\emsdk
```

### 3.2 Upstream sources

The build uses the official upstream repositories, unmodified except for the
patches tracked in this repo:

- [love2d/megasource](https://github.com/love2d/megasource) — pinned library set
  (SDL3, FreeType, OpenAL, enet, …), cloned to `build_love12\megasource`
- [love2d/love](https://github.com/love2d/love) — cloned to
  `build_love12\megasource\libs\love`

WebAssembly adaptations:

- `tools/patches/megasource-web.patch`
- `tools/patches/love-web-12.patch`

All build flags (`LOVE_JIT`, build type, SIMD/LTO/wasm-exceptions) live in
`tools/build-cache.cmake` and are applied with `cmake -C`, by both the Windows
script and CI, so the two paths cannot drift.

## 4. Build on Windows (one command)

```cmd
tools\build_engine_windows.bat
```

The script performs, in order:

1. Validates `EMSDK_DIR` and activates the SDK.
2. Clones or updates `love2d/megasource` into `build_love12\megasource`
   (`git reset --hard` + `git clean -fd` + `git pull`, so local edits there are
   discarded).
3. Applies `tools\patches\megasource-web.patch`.
4. Clones or updates `love2d/love` into `build_love12\megasource\libs\love`.
5. Applies `tools\patches\love-web-12.patch`.
6. Configures with `emcmake cmake … -G Ninja -C tools/build-cache.cmake`, which
   pins `LOVE_JIT=0`, `Release` and the SIMD/LTO/wasm-exceptions flags, then
   runs `ninja love`.
7. Post-processes the generated `love.js` with `tools/postprocess_love_js.js`.
8. Copies the binaries to `build_love12\` and `engines\12.0-dev\`, then writes
   `engines\12.0-dev\build-info.json` (commit, date, SHA-256).

Output:

```text
build_love12\love.js              build_love12\love.wasm
engines\12.0-dev\love.js           engines\12.0-dev\love.wasm
engines\12.0-dev\build-info.json
```

## 5. Build manually (Linux, macOS, or to reproduce CI)

From the repository root:

```bash
export EMSDK_DIR=/path/to/emsdk
source "$EMSDK_DIR/emsdk_env.sh"

REPO="$(pwd)"

git clone https://github.com/love2d/megasource.git build_love12/megasource
cd build_love12/megasource
git apply --reject --whitespace=fix "$REPO/tools/patches/megasource-web.patch"

git clone https://github.com/love2d/love.git libs/love
cd libs/love
git apply --reject --whitespace=fix "$REPO/tools/patches/love-web-12.patch"

cd "$REPO/build_love12/megasource"
mkdir -p cmake_out && cd cmake_out
emcmake cmake .. -G "Ninja" -C "$REPO/tools/build-cache.cmake"

ninja love
```

Then post-process and install into the repository:

```bash
node tools/postprocess_love_js.js build_love12/megasource/cmake_out/love/love.js

mkdir -p engines/12.0-dev
cp build_love12/megasource/cmake_out/love/love.js   engines/12.0-dev/
cp build_love12/megasource/cmake_out/love/love.wasm engines/12.0-dev/
node tools/write_build_info.js engines/12.0-dev
```

## 6. Test without touching production

```text
http://localhost:8000/player.html?v=12.0-dev&g=games/nogame.love
```

`v=12.0-dev` is a **local-only** channel declared in `engines/manifest.json`
(`"localOnly": true`). If `engines/12.0-dev/` is absent, the player shows an
actionable message instead of failing on a bare 404.

## 7. Promote to production

```bash
python tools/promote_engine.py            # engines/12.0-dev -> engines/12.0
python tools/promote_engine.py --dry-run  # preview only
```

The promotion step:

- refuses a build byte-identical to what is already in `engines/12.0/` (exit 2),
  so a no-op promotion cannot silently rewrite provenance;
- copies the previous binaries to `build_love12/previous/<UTC timestamp>/`;
- records `promotedAt`, source commit/date and per-file SHA-256 in
  `engines/manifest.json`, so `12.0` is never an unidentified binary;
- writes `engines/12.0/build-info.json` (gitignored).

`tools/build_engine_windows.bat` never writes to `engines/12.0/`; promotion is
always explicit.

## 8. Continuous integration

`.github/workflows/build-love12.yml` runs on:

- `workflow_dispatch`, with a `love_ref` input (branch or tag of `love2d/love`);
- pushes that touch `tools/patches/**` or the workflow file itself.

It uploads the `love-12-wasm-binaries` artifact containing `love.js`,
`love.wasm` and `build-info.json`. The artifact is **not** installed into
`engines/` automatically — unzip it into `engines/12.0-dev/`, validate it, then
run the promotion step.

## 9. Notes and troubleshooting

- **`-DLOVE_JIT=0` is required.** WebAssembly runs the plain Lua 5.1
  interpreter; LuaJIT cannot be used.
- **`-fwasm-exceptions` is required** by the SDL3/Emscripten port; builds without
  it fail at link time.
- **Patch failures after upstream drift** happen occasionally. The CI uses
  `git apply --reject` and leaves `.rej` files: inspect them and update the patch
  in `tools/patches/` rather than editing `build_love12/megasource`, which is
  reset and cleaned on every run.
- **`SharedArrayBuffer`** requires the COOP/COEP headers set by `server.py` and
  `.htaccess`. Without them the engine reports that the environment is not
  cross-origin isolated.
- **Payload size**: `love.wasm` is ~7.5 MB. Keep gzip/brotli enabled (both server
  paths already do) and the long-lived cache headers for `/engines/*.wasm|js`.
- **Node.js is a build-time dependency only**; the shipped runtime needs no
  Node.js.
- Build output (`build_love12/`) and the dev channel (`engines/12.0-dev/`) are
  gitignored.

