"""
Servidor HTTP e WebSocket-to-POSIX (TCP/UDP) Bridge para love.js
Zero dependências externas (apenas biblioteca padrão Python).
Suporta execução local e deploy em nuvem (Render, Railway, Fly.io, Heroku, Docker, VPS).
"""

import http.server
import socketserver
import os
import sys
import json
import socket
import select
import threading
import struct
import hashlib
import base64
import urllib.parse
import io
import gzip
import zipfile
import re

# ==============================================================================
# CONFIGURAÇÃO DE AMBIENTE (NUVEM & LOCAL)
# ==============================================================================
# No deploy em nuvem, $PORT e $HOST são injetados automaticamente pela plataforma.
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", os.environ.get("HTTP_PORT", 8000)))

# Porta legada secundária opcional (útil para testes locais se disponível)
DEFAULT_BRIDGE_PORT = 8088 if PORT != 8088 else 0
BRIDGE_PORT = int(os.environ.get("BRIDGE_PORT", DEFAULT_BRIDGE_PORT))

# Alvo padrão para onde os pacotes de rede devem ser direcionados se o cliente não especificar
DEFAULT_BRIDGE_TARGET = os.environ.get("BRIDGE_TARGET", "127.0.0.1:36963")

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


# ==============================================================================
# 0. POLÍTICA DE EXPOSIÇÃO DE ARQUIVOS
# ==============================================================================
# O servidor roda a partir da raiz do repositório. Apenas os caminhos abaixo
# são servidos como estáticos; qualquer outro (ex.: .git/, build_love12/,
# tools/, docs/, server.py, __pycache__) responde 404.
PUBLIC_FILES = {"", "index.html", "player.html", "favicon.ico"}
PUBLIC_PREFIXES = ("engines/", "games/", "api/", "bridge")


def is_public_path(url_path):
    """Retorna True somente para caminhos que podem ser expostos publicamente."""
    rel = urllib.parse.unquote(url_path or "/")
    parts = [p for p in rel.split("/") if p]
    if not parts:
        return True  # raiz -> index.html
    norm = "/".join(parts)
    # Bloqueia arquivos/pastas ocultos (.git, .vscode, .htaccess, .github, ...)
    if any(p.startswith(".") for p in parts):
        return False
    # Bloqueia travessia de diretório
    if ".." in parts:
        return False
    if norm in PUBLIC_FILES:
        return True
    return any(
        norm == prefix.rstrip("/") or norm.startswith(prefix)
        for prefix in PUBLIC_PREFIXES
    )


# ==============================================================================
# 1. UTILITÁRIOS WEBSOCKET (RFC 6455)
# ==============================================================================
def ws_send_frame(sock, data, opcode=0x2):
    """Envia um frame WebSocket binário (0x2) ou controle."""
    b1 = 0x80 | (opcode & 0x0F)
    payload_len = len(data)
    if payload_len < 126:
        header = bytearray([b1, payload_len])
    elif payload_len <= 65535:
        header = bytearray([b1, 126]) + struct.pack("!H", payload_len)
    else:
        header = bytearray([b1, 127]) + struct.pack("!Q", payload_len)
    sock.sendall(header + data)


def ws_recv_frame(sock):
    """Recebe e decodifica um frame WebSocket."""
    try:
        header = sock.recv(2)
        if not header or len(header) < 2:
            return None, None
        b1, b2 = header[0], header[1]
        fin = (b1 & 0x80) != 0
        opcode = b1 & 0x0F
        masked = (b2 & 0x80) != 0
        payload_len = b2 & 0x7F

        if payload_len == 126:
            ext = sock.recv(2)
            if len(ext) < 2:
                return None, None
            payload_len = struct.unpack("!H", ext)[0]
        elif payload_len == 127:
            ext = sock.recv(8)
            if len(ext) < 8:
                return None, None
            payload_len = struct.unpack("!Q", ext)[0]

        mask = sock.recv(4) if masked else None

        body = bytearray()
        while len(body) < payload_len:
            chunk = sock.recv(min(4096, payload_len - len(body)))
            if not chunk:
                return None, None
            body.extend(chunk)

        if masked and mask:
            for i in range(len(body)):
                body[i] ^= mask[i % 4]

        return opcode, bytes(body)
    except Exception:
        return None, None


def ws_handshake(sock):
    """Realiza o handshake RFC 6455 em um socket TCP bruto (para porta legada)."""
    request_data = b""
    while b"\r\n\r\n" not in request_data:
        chunk = sock.recv(1024)
        if not chunk:
            return None, None
        request_data += chunk

    headers = {}
    lines = request_data.decode("utf-8", "ignore").split("\r\n")
    first_line = lines[0]
    path = first_line.split(" ")[1] if len(first_line.split(" ")) > 1 else "/"

    for line in lines[1:]:
        if ": " in line:
            k, v = line.split(": ", 1)
            headers[k.lower()] = v

    key = headers.get("sec-websocket-key")
    if not key:
        return None, None

    accept_val = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()

    subprotocol_header = ""
    client_proto = headers.get("sec-websocket-protocol", "")
    if "binary" in client_proto:
        subprotocol_header = "Sec-WebSocket-Protocol: binary\r\n"

    response = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept_val}\r\n"
        f"{subprotocol_header}\r\n"
    )
    sock.sendall(response.encode())
    return path, headers


# ==============================================================================
# 2. SESSÃO BRIDGE WEBSOCKET-TO-POSIX (UDP & TCP)
# ==============================================================================
def handle_bridge_session(ws_sock, client_addr, path):
    """Gerencia a sessão multiplexada de rede e faz relay transparente para UDP ou TCP nativo."""
    try:
        parsed = urllib.parse.urlparse(path)
        qs = urllib.parse.parse_qs(parsed.query)

        # Destino configurado na URL: ?target=127.0.0.1:36963&type=auto ou path /bridge/127.0.0.1:36963
        target = qs.get("target", [""])[0]
        net_type = qs.get("type", ["auto"])[0].lower()

        if not target:
            clean_path = parsed.path.strip("/")
            if clean_path.startswith("bridge/"):
                clean_path = clean_path[len("bridge/"):].strip("/")
            if ":" in clean_path:
                target = clean_path

        # Permite redirecionar localhost/127.0.0.1 para um servidor configurado no ambiente de nuvem
        env_bridge_target = os.environ.get("BRIDGE_TARGET")
        if not target:
            target = env_bridge_target or DEFAULT_BRIDGE_TARGET
        elif env_bridge_target and (target.startswith("127.0.0.1:") or target.startswith("localhost:")):
            target = env_bridge_target

        parts = target.split(":")
        target_host = parts[0]
        target_port = int(parts[1]) if len(parts) > 1 else 36963

        # Resolve o IP do host uma vez para evitar overhead em cada pacote UDP
        try:
            target_ip = socket.gethostbyname(target_host)
        except Exception as e:
            print(f"[Bridge] Aviso ao resolver DNS para {target_host}: {e}")
            target_ip = target_host

        print(f"[Bridge] Conexão ativa: {client_addr} -> {target_ip}:{target_port} ({target_host}) [modo: {net_type}]")

        # -------------------------------------------------------------
        # Modo UDP (Padrão para jogos LÖVE / ENet / TS2D)
        # -------------------------------------------------------------
        if net_type in ("udp", "auto"):
            udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            udp_sock.setblocking(False)

            stop_event = threading.Event()

            # Thread para ler UDP nativo do servidor de jogo e despachar para o navegador via WebSocket
            def udp_to_ws():
                while not stop_event.is_set():
                    try:
                        r, _, _ = select.select([udp_sock], [], [], 0.05)
                        if r:
                            data, _ = udp_sock.recvfrom(65535)
                            ws_send_frame(ws_sock, data, opcode=0x2)
                    except Exception:
                        break

            threading.Thread(target=udp_to_ws, daemon=True).start()

            # Loop principal da thread: lê quadros WebSocket do navegador e despacha via UDP nativo
            while True:
                opcode, data = ws_recv_frame(ws_sock)
                if opcode is None or opcode == 0x8:  # Desconexão ou frame Close
                    break
                if opcode in (0x1, 0x2):  # Dados binários ou texto
                    # Ignora controle de porta do Emscripten (\xFF\xFF\xFF\xFFport<port>)
                    if len(data) == 10 and data.startswith(b"\xff\xff\xff\xffport"):
                        continue
                    udp_sock.sendto(data, (target_ip, target_port))
                elif opcode == 0x9:  # Ping
                    ws_send_frame(ws_sock, data, opcode=0xA)  # Pong
                elif opcode == 0xA:  # Pong recebido
                    continue

            stop_event.set()
            udp_sock.close()

        # -------------------------------------------------------------
        # Modo TCP (Para protocolos orientados a conexão)
        # -------------------------------------------------------------
        else:
            tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            tcp_sock.connect((target_ip, target_port))
            tcp_sock.setblocking(False)

            stop_event = threading.Event()

            def tcp_to_ws():
                while not stop_event.is_set():
                    try:
                        r, _, _ = select.select([tcp_sock], [], [], 0.05)
                        if r:
                            data = tcp_sock.recv(4096)
                            if not data:
                                break
                            ws_send_frame(ws_sock, data, opcode=0x2)
                    except Exception:
                        break

            threading.Thread(target=tcp_to_ws, daemon=True).start()

            while True:
                opcode, data = ws_recv_frame(ws_sock)
                if opcode is None or opcode == 0x8:
                    break
                if opcode in (0x1, 0x2):
                    tcp_sock.sendall(data)
                elif opcode == 0x9:
                    ws_send_frame(ws_sock, data, opcode=0xA)
                elif opcode == 0xA:
                    continue

            stop_event.set()
            tcp_sock.close()

    except Exception as e:
        print(f"[Bridge] Sessão finalizada para {client_addr}: {e}")
    finally:
        try:
            ws_sock.close()
        except Exception:
            pass
        print(f"[Bridge] Desconectado: {client_addr}")


# ==============================================================================
# 2b. AUTO-DETECÇÃO DE JOGOS
# ==============================================================================
GAMES_DIR = os.path.join(ROOT_DIR, "games")
_VERSION_RE = re.compile(r"""\.version\s*=\s*["'](\d+)\.(\d+)""")


def _format_size(n):
    return f"{n / (1024 * 1024):.1f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


def _version_from_conf(text):
    """Extrai t.version do conf.lua e mapeia para uma engine disponível."""
    m = _VERSION_RE.search(text or "")
    if not m:
        return "12.0"
    return "11.5" if int(m.group(1)) <= 11 else "12.0"


def _read_conf_from_love(path):
    try:
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.endswith("conf.lua")]
            if names:
                names.sort(key=lambda n: n.count("/"))  # prefere a raiz
                return zf.read(names[0]).decode("utf-8", "ignore")
    except Exception:
        pass
    return ""


def _folder_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def detect_games():
    """Lista .love e pastas de projeto (com main.lua) em games/, mesclando metadados do games.json."""
    meta = []
    try:
        with open(os.path.join(GAMES_DIR, "games.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except Exception:
        pass
    by_file = {m.get("filename", "").replace("\\", "/").rstrip("/"): m for m in meta if isinstance(m, dict)}

    detected = []
    if os.path.isdir(GAMES_DIR):
        for name in sorted(os.listdir(GAMES_DIR), key=str.lower):
            full = os.path.join(GAMES_DIR, name)
            if os.path.isfile(full) and name.lower().endswith(".love"):
                conf, size = _read_conf_from_love(full), os.path.getsize(full)
                title = os.path.splitext(name)[0]
            elif os.path.isdir(full) and os.path.exists(os.path.join(full, "main.lua")):
                conf_path = os.path.join(full, "conf.lua")
                conf = open(conf_path, encoding="utf-8", errors="ignore").read() if os.path.exists(conf_path) else ""
                size, title = _folder_size(full), name
            else:
                continue
            rel = f"games/{name}"
            entry = {
                "id": name,
                "title": title,
                "filename": rel,
                "recommendedVersion": _version_from_conf(conf),
                "description": "",
                "size": _format_size(size),
            }
            # Metadados manuais do games.json têm prioridade (campos não vazios)
            entry.update({k: v for k, v in by_file.pop(rel, {}).items() if v not in ("", None)})
            detected.append(entry)

    # Entradas do games.json cujo arquivo não foi encontrado são ignoradas
    return detected


# ==============================================================================
# 3. REQUISIÇÃO HTTP & MULTIPLEXADOR DE WEBSOCKET NA MESMA PORTA
# ==============================================================================
COMPRESSIBLE_EXTS = (".wasm", ".js", ".html", ".css", ".json", ".lua", ".svg", ".txt", ".love")
_GZIP_CACHE = {}
_GZIP_CACHE_LOCK = threading.Lock()
_GZIP_MAX_FILE_BYTES = 50 * 1024 * 1024  # 50 MB


def _get_gzipped_file(disk_path, st):
    """Retorna versão gzip em cache (invalidada por mtime/tamanho)."""
    key = (disk_path, st.st_mtime_ns, st.st_size)
    with _GZIP_CACHE_LOCK:
        cached = _GZIP_CACHE.get(disk_path)
        if cached and cached[0] == key:
            return cached[1]
    with open(disk_path, "rb") as f:
        compressed = gzip.compress(f.read(), compresslevel=6)
    with _GZIP_CACHE_LOCK:
        if len(_GZIP_CACHE) > 64:
            _GZIP_CACHE.clear()
        _GZIP_CACHE[disk_path] = (key, compressed)
    return compressed


class LoveHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT_DIR, **kwargs)

    def _accepts_gzip(self):
        return "gzip" in self.headers.get("Accept-Encoding", "").lower()

    def end_headers(self):
        # Cabeçalhos essenciais para WebAssembly, SharedArrayBuffer, CORS e isolamento de contexto
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Expose-Headers", "X-Uncompressed-Length, Content-Length")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        parsed_path = urllib.parse.urlparse(getattr(self, "path", "")).path
        if parsed_path.startswith("/engines/") and parsed_path.endswith((".wasm", ".js")):
            # Permite cache HTTP e cache de código compilado WebAssembly no navegador
            self.send_header("Cache-Control", "public, max-age=604800")
        else:
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_OPTIONS(self):
        # Suporte a preflight CORS
        self.send_response(200, "OK")
        self.end_headers()

    def send_head(self):
        # Cobre também requisições HEAD, que não passam por do_GET
        if not is_public_path(urllib.parse.urlparse(self.path).path):
            self.send_error(404, "Not Found")
            return None
        return super().send_head()

    def guess_type(self, path):
        # Garante tipos MIME corretos para binários LÖVE e WebAssembly
        if path.endswith(".wasm"):
            return "application/wasm"
        elif path.endswith(".love"):
            return "application/x-love-game"
        elif path.endswith(".lua"):
            return "text/plain; charset=utf-8"
        elif path.endswith(".json"):
            return "application/json"
        return super().guess_type(path)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)

        # -------------------------------------------------------------
        # 0. LISTA DE EXPOSIÇÃO (nunca serve .git, build, docs, tools, ...)
        # -------------------------------------------------------------
        if not is_public_path(parsed.path):
            self.send_error(404, "Not Found")
            return

        # -------------------------------------------------------------
        # A. MULTIPLEXAÇÃO WEBSOCKET NA MESMA PORTA HTTP (/bridge)
        # -------------------------------------------------------------
        upgrade_hdr = self.headers.get("Upgrade", "").lower()
        is_bridge_path = parsed.path == "/bridge" or parsed.path.startswith("/bridge?") or parsed.path.startswith("/bridge/")

        if upgrade_hdr == "websocket" or is_bridge_path:
            # Se a requisição foi para /bridge sem headers WebSocket (ex: navegador visitando por engano)
            if upgrade_hdr != "websocket":
                msg = b"L\xc3\x96VE.js WebSocket Bridge multiplexer. Please connect using a WebSocket client (ws:// or wss://).\n"
                self.send_response(426, "Upgrade Required")
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Upgrade", "websocket")
                self.send_header("Connection", "Upgrade")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                self.wfile.write(msg)
                return

            key = self.headers.get("Sec-WebSocket-Key")
            if not key:
                self.send_error(400, "Sec-WebSocket-Key header missing")
                return

            accept_val = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()

            subprotocol_header = ""
            client_proto = self.headers.get("Sec-WebSocket-Protocol", "")
            if "binary" in client_proto:
                subprotocol_header = "Sec-WebSocket-Protocol: binary\r\n"

            handshake_resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept_val}\r\n"
                f"{subprotocol_header}\r\n"
            )
            # Envia diretamente no socket e transfere o controle para o relay
            self.connection.sendall(handshake_resp.encode("utf-8"))
            self.close_connection = True
            handle_bridge_session(self.connection, self.client_address, self.path)
            return

        # -------------------------------------------------------------
        # B. ENDPOINT DE STATUS DA BRIDGE
        # -------------------------------------------------------------
        if parsed.path == "/api/bridge_status":
            payload = json.dumps({
                "active": True,
                "host": HOST,
                "port": PORT,
                "bridge_path": "/bridge",
                "unified": True,
                "secondary_bridge_port": BRIDGE_PORT if BRIDGE_PORT > 0 and BRIDGE_PORT != PORT else None
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        # -------------------------------------------------------------
        # B2. AUTO-DETECÇÃO DE JOGOS NA PASTA games/
        # -------------------------------------------------------------
        if parsed.path == "/api/games":
            payload = json.dumps(detect_games(), ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        # -------------------------------------------------------------
        # C. COMPACTAÇÃO EM MEMÓRIA PARA PASTAS ABERTAS DE PROJETO
        # -------------------------------------------------------------
        rel_path = urllib.parse.unquote(parsed.path.lstrip("/"))
        disk_path = os.path.join(ROOT_DIR, rel_path)
        if os.path.isdir(disk_path) and (
            os.path.exists(os.path.join(disk_path, "main.lua")) or
            os.path.exists(os.path.join(disk_path, "conf.lua"))
        ):
            try:
                zbuf = io.BytesIO()
                # ZIP_STORED evita descompressão extra dentro do Wasm; o transporte HTTP aplica gzip.
                with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_STORED) as zf:
                    for root, _, files in os.walk(disk_path):
                        for file in files:
                            full_f = os.path.join(root, file)
                            arc_f = os.path.relpath(full_f, disk_path)
                            zf.write(full_f, arc_f)
                data = zbuf.getvalue()
                raw_len = len(data)
                use_gzip = self._accepts_gzip()
                if use_gzip:
                    data = gzip.compress(data, compresslevel=5)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-love-game")
                if use_gzip:
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Vary", "Accept-Encoding")
                    self.send_header("X-Uncompressed-Length", str(raw_len))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", f'inline; filename="{os.path.basename(rel_path)}.love"')
                self.end_headers()
                self.wfile.write(data)
                return
            except Exception as e:
                print(f"[Error zipping open directory {disk_path}]: {e}")

        # -------------------------------------------------------------
        # D. SERVIÇO PADRÃO DE ARQUIVOS ESTÁTICOS (COM GZIP EM CACHE)
        # -------------------------------------------------------------
        if (
            self._accepts_gzip()
            and not self.headers.get("Range")
            and os.path.isfile(disk_path)
            and disk_path.lower().endswith(COMPRESSIBLE_EXTS)
        ):
            try:
                st = os.stat(disk_path)
                if 1024 <= st.st_size <= _GZIP_MAX_FILE_BYTES:
                    compressed = _get_gzipped_file(disk_path, st)
                    self.send_response(200)
                    self.send_header("Content-Type", self.guess_type(disk_path))
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Vary", "Accept-Encoding")
                    self.send_header("X-Uncompressed-Length", str(st.st_size))
                    self.send_header("Content-Length", str(len(compressed)))
                    self.send_header("Last-Modified", self.date_time_string(st.st_mtime))
                    self.end_headers()
                    self.wfile.write(compressed)
                    return
            except Exception as e:
                print(f"[Error gzipping static file {disk_path}]: {e}")

        super().do_GET()


# ==============================================================================
# 4. SERVIDOR MULTI-THREADING (ESSENCIAL PARA CONEXÕES PERSISTENTES)
# ==============================================================================
class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def start_standalone_bridge(port):
    """Ouvinte legada em porta secundária caso disponível e desejado."""
    try:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("0.0.0.0", port))
        server.listen(10)
        print(f"[Bridge Standalone] Ouvinte secundário ativo na porta {port}...")
        while True:
            try:
                client, addr = server.accept()
                path, _ = ws_handshake(client)
                if path:
                    t = threading.Thread(target=handle_bridge_session, args=(client, addr, path), daemon=True)
                    t.start()
                else:
                    client.close()
            except Exception:
                break
    except Exception as e:
        print(f"[Bridge Standalone] Nota: Porta secundária {port} não disponível ({e}). A multiplexação na porta principal ({PORT}) continua 100% ativa.")


# ==============================================================================
# 5. INICIALIZAÇÃO
# ==============================================================================
if __name__ == "__main__":
    # Permite passar porta opcional via linha de comando: python server.py 8080
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        PORT = int(sys.argv[1])

    print("=" * 65)
    print("  LÖVE.JS CLOUD & LOCAL SERVER (HTTP + UNIFIED WEBSOCKET BRIDGE)")
    print("=" * 65)

    # Inicia ouvinte secundária apenas se configurada e diferente da porta principal
    if BRIDGE_PORT > 0 and BRIDGE_PORT != PORT:
        bridge_thread = threading.Thread(target=start_standalone_bridge, args=(BRIDGE_PORT,), daemon=True)
        bridge_thread.start()

    with ThreadingHTTPServer((HOST, PORT), LoveHTTPRequestHandler) as httpd:
        display_host = "localhost" if HOST in ("0.0.0.0", "") else HOST
        print(f"[HTTP]   Web Hub:          http://{display_host}:{PORT}/index.html")
        print(f"[HTTP]   Player direto:    http://{display_host}:{PORT}/player.html")
        print(f"[Bridge] WebSocket Bridge: ws://{display_host}:{PORT}/bridge (porta unificada)")
        print(f"[Bridge] Alvo de rede:    {DEFAULT_BRIDGE_TARGET}")
        print(f"[Nuvem]  Pronto para Cloud: HOST={HOST}, PORT={PORT} (Multi-threaded)")
        print("-" * 65)
        print("Pressione Ctrl+C para encerrar.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nEncerrando servidores...")
            httpd.server_close()
            sys.exit(0)
