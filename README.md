# love.js

Run [LÖVE](https://love2d.org) 11.5 and 12.0 apps and games directly in the browser via WebAssembly, without a build step or Node.js runtime.

Based on [2dengine/love.js](https://github.com/2dengine/love.js), [Davidobot/love.js](https://github.com/Davidobot/love.js), and [TannerRogalsky/love.js](https://github.com/TannerRogalsky/love.js/).

## Quick Start

Start the local HTTP server and WebSocket-to-POSIX (TCP/UDP) bridge:

- **Windows**: run `start.bat` (or `python server.py`)
- **macOS / Linux**: run `python3 server.py`

Then open:
- **Web Hub**: `http://localhost:8000/index.html`
- **Direct Player**: `http://localhost:8000/player.html?v=12.0&g=games/nogame.love`

`server.py` has zero external dependencies (Python standard library only) and automatically sets the required `Cross-Origin-Opener-Policy` and `Cross-Origin-Embedder-Policy` headers.

## Workspace Layout

```text
love.js/
├── index.html                 # Web Hub (game launcher UI)
├── player.html                # LÖVE WASM player (supports 11.5 and 12.0)
├── server.py                  # Local/cloud HTTP server + TCP/UDP WebSocket bridge
├── start.bat                  # Windows launcher (local, gitignored)
├── .htaccess                  # Apache COOP/COEP/CSP and compression headers
├── engines/
│   ├── manifest.json          # Engine catalog (id, dir, runtime, status, hashes)
│   ├── 11.5/                  # LÖVE 11.5 WASM + Lua helper scripts
│   ├── 12.0/                  # LÖVE 12.0 WASM (production)
│   ├── 12.0-dev/              # Local LÖVE 12.0 dev build (gitignored)
│   └── lua/                   # Shared Lua shims (bit.lua)
├── games/
│   ├── games.json             # Optional game catalog metadata
│   ├── nogame.love            # Default tracked demo
│   └── ...                    # Local .love packages or project folders (gitignored)
├── tools/
│   ├── build_engine_windows.bat # Local Emscripten build script for LÖVE 12
│   ├── build-cache.cmake      # Shared CMake flags (JIT, build type, SIMD/LTO)
│   ├── postprocess_love_js.js # Emscripten JS post-processor
│   ├── write_build_info.js    # Records commit/date/SHA-256 of a build
│   ├── promote_engine.py      # Dev -> production promotion (with backup)
│   └── patches/               # Upstream megasource & love2d WebAssembly patches
├── tests/
│   ├── run_all.py             # Runs the Python + Node suites (no deps)
│   ├── test_server.py         # File exposure, game discovery, WS framing
│   ├── test_manifest.py       # Engine catalog vs. binaries on disk
│   ├── test_promote_engine.py # Promotion gate behaviour
│   └── test_player_engines.js # Executes the real engine resolution code
├── docs/
│   └── compile_instructions.md
└── .github/workflows/
    ├── build-love12.yml       # GitHub Actions CI build for LÖVE 12 WASM
    └── tests.yml              # Runs the test suite on push/PR
```

## Adding Games

Drop any `.love` file or unzipped LÖVE project folder (containing `main.lua`) into `games/`.

- When running via `server.py`, games in `games/` are auto-detected at `/api/games`.
- You can optionally add display metadata (title, recommended engine version, description) in `games/games.json`.

## Player Query Parameters

`player.html` accepts the following URL parameters:
- `g` — Path to the `.love` file or project folder (defaults to `games/nogame.love`)
- `v` — Engine id from `engines/manifest.json` (`11.5`, `12.0`). `12.0-dev` is a
  local-only development channel that exists only after running the build
  script; unknown ids fail with a clear error instead of silently falling back.

## Building LÖVE 12 WASM

- **Local (Windows)**: Run `tools/build_engine_windows.bat` (set `EMSDK_DIR` if your Emscripten SDK is not at `%USERPROFILE%\Documents\GitHub\emsdk`). Outputs are copied to `build_love12/` and `engines/12.0-dev/`.
- **Promote to production**: after validating `?v=12.0-dev`, run `python tools/promote_engine.py`. It refuses to promote a build that is byte-identical to what is already in production, backs up the previous binaries to `build_love12/previous/<timestamp>/`, and records commit/date/SHA-256 in `engines/manifest.json`. The build script never writes to `engines/12.0/`.
- **CI**: Trigger the `.github/workflows/build-love12.yml` workflow in GitHub Actions.
- See `docs/compile_instructions.md` for additional details.

## Tests

```bash
python tests/run_all.py
```

Runs the `unittest` suite (server file exposure, game discovery, WebSocket framing,
engine manifest vs. on-disk hashes, promotion gate) and the Node harness that
executes the real engine-resolution code from `player.html`. No third-party
dependencies; Node is only needed for the player harness and build scripts.

## Static Web Server Deployment

If hosting statically without `server.py`, your web server must send these HTTP headers so `SharedArrayBuffer` / WASM works:

```apache
Header set Cross-Origin-Opener-Policy "same-origin"
Header set Cross-Origin-Embedder-Policy "require-corp"
Header set Content-Security-Policy "script-src 'self' 'unsafe-eval';"
```

The included `.htaccess` configures these headers automatically on Apache (requires `AllowOverride` and `mod_headers`).

## Limitations

- Games run slower than desktop LÖVE because WebAssembly does not use LuaJIT.
- WebGL shaders have stricter rules than desktop OpenGL.
- Browser restrictions apply to audio and fullscreen prior to a user gesture, clipboard access, and raw sockets (use `server.py`'s WebSocket bridge for TCP/UDP).

## Privacy

`love.js` uses IndexedDB locally in the user's browser to cache game packages and save data. No personal information is collected or transmitted by `love.js`.

## Credits

- [LÖVE](https://love2d.org) by LÖVE Development Team (zLib License)
- [Front-end and improvements](https://2dengine.com/doc) by 2dengine LLC (MIT License)
- [Emscripten port](https://github.com/Davidobot/love.js) by David Khachaturov (MIT License)
- [Original port](https://github.com/TannerRogalsky/love.js/) by Tanner Rogalsky (MIT License)
- [CSS spinner](https://projects.lukehaas.me/css-loaders/) by Luke Haas (MIT License)
- [print](https://github.com/MrcSnm/Love.js-Api-Player) technique by Marcelo Silva Nascimento Mancini (MIT License)
- [io.read](https://github.com/HamdyElzanqali/love-with-js) technique by Hamdy Elzanqali
