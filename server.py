"""
Servidor HTTP e WebSocket-to-POSIX (TCP/UDP) Bridge para love.js
Zero dependências externas (apenas biblioteca padrão Python).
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

HTTP_PORT = 8000
BRIDGE_PORT = 8088
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))

# ==============================================================================
# 1. SERVIDOR HTTP COM SUPORTE A MANIFESTO E CABEÇALHOS WASM / COOP / COEP
# ==============================================================================
class LoveHTTPRequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT_DIR, **kwargs)

    def end_headers(self):
        # Cabeçalhos essenciais para WebAssembly, SharedArrayBuffer e isolamento
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def guess_type(self, path):
        # Garante tipos MIME corretos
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
        
        # Status da bridge
        if parsed.path == "/api/bridge_status":
            payload = json.dumps({"active": True, "bridge_port": BRIDGE_PORT}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        # Suporte a pastas abertas de projeto: se a requisição for para um diretório que contenha main.lua ou conf.lua,
        # ou se solicitado diretamente, compacta a pasta dinamicamente como um arquivo .love na memória!
        rel_path = urllib.parse.unquote(parsed.path.lstrip("/"))
        disk_path = os.path.join(ROOT_DIR, rel_path)
        if os.path.isdir(disk_path) and (
            os.path.exists(os.path.join(disk_path, "main.lua")) or
            os.path.exists(os.path.join(disk_path, "conf.lua"))
        ):
            try:
                import io
                import zipfile
                zbuf = io.BytesIO()
                with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
                    for root, _, files in os.walk(disk_path):
                        for file in files:
                            full_f = os.path.join(root, file)
                            arc_f = os.path.relpath(full_f, disk_path)
                            zf.write(full_f, arc_f)
                data = zbuf.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", "application/x-love-game")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Disposition", f'inline; filename="{os.path.basename(rel_path)}.love"')
                self.end_headers()
                self.wfile.write(data)
                return
            except Exception as e:
                print(f"[Error zipping open directory {disk_path}]: {e}")

        super().do_GET()


# ==============================================================================
# 2. WEBSOCKET-TO-POSIX (TCP & UDP) BRIDGE SERVER
# ==============================================================================
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

def ws_handshake(sock):
    """Realiza o handshake RFC 6455 do WebSocket."""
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

    # Suporte ao subprotocolo 'binary' do Emscripten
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

def ws_recv_frame(sock):
    """Recebe e decodifica um frame WebSocket."""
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
        if len(ext) < 2: return None, None
        payload_len = struct.unpack("!H", ext)[0]
    elif payload_len == 127:
        ext = sock.recv(8)
        if len(ext) < 8: return None, None
        payload_len = struct.unpack("!Q", ext)[0]

    mask = sock.recv(4) if masked else None

    # Lê o corpo do frame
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

def ws_send_frame(sock, data, opcode=0x2):
    """Envia um frame WebSocket binário (ou texto)."""
    b1 = 0x80 | (opcode & 0x0F)
    payload_len = len(data)
    if payload_len < 126:
        header = bytearray([b1, payload_len])
    elif payload_len <= 65535:
        header = bytearray([b1, 126]) + struct.pack("!H", payload_len)
    else:
        header = bytearray([b1, 127]) + struct.pack("!Q", payload_len)
    sock.sendall(header + data)

def handle_bridge_client(ws_sock, client_addr):
    """Gerencia a sessão de um cliente WebSocket e faz relay para UDP ou TCP."""
    try:
        path, headers = ws_handshake(ws_sock)
        if not path:
            ws_sock.close()
            return

        parsed = urllib.parse.urlparse(path)
        qs = urllib.parse.parse_qs(parsed.query)

        # Destino configurado na URL: ?target=127.0.0.1:36963&type=udp ou path direto /127.0.0.1:36963
        target = qs.get("target", [""])[0]
        net_type = qs.get("type", ["auto"])[0].lower()

        if not target:
            # Tenta extrair do caminho (ex: /127.0.0.1:36963)
            clean_path = parsed.path.strip("/")
            if ":" in clean_path:
                target = clean_path

        if not target:
            target = "127.0.0.1:36963" # Fallback padrão para TS2D / game server

        parts = target.split(":")
        target_host = parts[0]
        target_port = int(parts[1]) if len(parts) > 1 else 36963

        print(f"[Bridge] Nova conexão de {client_addr} -> Alvo {target_host}:{target_port} (modo: {net_type})")

        # Modo UDP
        if net_type in ("udp", "auto"):
            udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            udp_sock.setblocking(False)

            stop_event = threading.Event()

            # Thread para ler UDP do destino e enviar para o WebSocket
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

            # Loop principal: lê WebSocket e envia UDP para o destino
            while True:
                opcode, data = ws_recv_frame(ws_sock)
                if opcode is None or opcode == 0x8: # Close
                    break
                if opcode == 0x2: # Binary
                    # Verifica cabeçalho especial do Emscripten para sport: \xFF\xFF\xFF\xFFport<port>
                    if len(data) == 10 and data.startswith(b"\xff\xff\xff\xffport"):
                        # Pacote de controle de porta do Emscripten, ignora no envio UDP nativo
                        continue
                    udp_sock.sendto(data, (target_host, target_port))
                elif opcode == 0x9: # Ping
                    ws_send_frame(ws_sock, data, opcode=0xA)

            stop_event.set()
            udp_sock.close()

        # Modo TCP
        else:
            tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            tcp_sock.connect((target_host, target_port))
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
                if opcode == 0x2:
                    tcp_sock.sendall(data)
                elif opcode == 0x9:
                    ws_send_frame(ws_sock, data, opcode=0xA)

            stop_event.set()
            tcp_sock.close()

    except Exception as e:
        print(f"[Bridge] Erro na sessão de {client_addr}: {e}")
    finally:
        try:
            ws_sock.close()
        except:
            pass
        print(f"[Bridge] Conexão encerrada para {client_addr}")


def start_bridge_server():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("0.0.0.0", BRIDGE_PORT))
    server.listen(10)
    print(f"[Bridge] Servidor WebSocket-to-UDP/TCP ouvindo na porta {BRIDGE_PORT}...")
    while True:
        try:
            client, addr = server.accept()
            t = threading.Thread(target=handle_bridge_client, args=(client, addr), daemon=True)
            t.start()
        except Exception as e:
            print(f"[Bridge] Erro ao aceitar conexão: {e}")


# ==============================================================================
# 3. EXECUÇÃO PRINCIPAL
# ==============================================================================
if __name__ == "__main__":
    print("=" * 60)
    print("  LÖVE.JS SERVER & WEBSOCKET BRIDGE (TCP/UDP)")
    print("=" * 60)

    # Inicia a Bridge em thread secundária
    bridge_thread = threading.Thread(target=start_bridge_server, daemon=True)
    bridge_thread.start()

    # Inicia o Servidor HTTP na thread principal
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("", HTTP_PORT), LoveHTTPRequestHandler) as httpd:
        print(f"[HTTP] Servidor Web ativo: http://localhost:{HTTP_PORT}")
        print(f"[HTTP] Hub disponível em: http://localhost:{HTTP_PORT}/index.html")
        print(f"[Bridge] Bridge UDP/TCP ativa: ws://localhost:{BRIDGE_PORT}")
        print("Pressione Ctrl+C para encerrar.")
        print("-" * 60)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nEncerrando servidores...")
            httpd.server_close()
            sys.exit(0)

