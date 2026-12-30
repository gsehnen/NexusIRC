"""Threaded TCP/TLS transport; callbacks are bridged to Qt by signals."""
import base64
import hashlib
import queue
import socket
import ssl
import threading
import time
from .protocol import DEFAULT_QUIT, parse, pack, atom


def fingerprint(pem):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).digest().hex(":").upper()


def certificate_for(profile, pem):
    return {"host": profile.host.lower(), "port": profile.port, "pem": pem}


class IRCConnection:
    def __init__(self, profile, password, sasl_password, on_message, on_status, *,
                 nick_password="", oper_password="", on_certificate=None):
        self.profile = profile
        self.password = password
        self.sasl_password = sasl_password
        self.nick_password = nick_password
        self.oper_password = oper_password
        self.on_message, self.on_status = on_message, on_status
        self.on_certificate = on_certificate
        self.stop_event = threading.Event()
        self._quit = None
        self.pending = queue.Queue(maxsize=256)
        self.sock = None
        self.thread = None
        self.capabilities = set()
        self.ready = False
        self.connected = False

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self, reason=None):
        try:
            data = pack("QUIT :" + (reason or self.profile.quit_message or DEFAULT_QUIT))
        except ValueError:
            data = pack("QUIT :" + DEFAULT_QUIT)
        self._stop_with(data)

    def _stop_with(self, data):
        if self.stop_event.is_set():
            return
        # Only the transport thread writes to the socket, including TLS shutdown.
        if self.ready:
            self._quit = data
        self.stop_event.set()
        sock = self.sock
        if sock and self._quit is None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def send(self, line):
        data = pack(line)
        if not self.ready or self.stop_event.is_set():
            raise ValueError("Aguarde o registro na rede.")
        if line.lstrip().partition(" ")[0].upper() == "QUIT":
            self._stop_with(data)
            return
        try:
            self.pending.put_nowait(data)
        except queue.Full as exc:
            raise ValueError("Fila de envio cheia.") from exc

    def _run(self):
        delay = 3
        while not self.stop_event.is_set():
            try:
                self._session()
            except ssl.SSLCertVerificationError as exc:
                if not self.stop_event.is_set():
                    self.on_status(f"Conexão bloqueada pelo TLS. {exc}", False)
                break
            except (OSError, ValueError) as exc:
                if not self.stop_event.is_set():
                    self.on_status(f"Erro de conexão: {exc}", False)
            finally:
                self.ready = self.connected = False
                if self.sock:
                    if self._quit:
                        try:
                            self.sock.sendall(self._quit)
                        except OSError:
                            pass
                    try:
                        self.sock.close()
                    except OSError:
                        pass
                    self.sock = None
                while True:
                    try:
                        self.pending.get_nowait()
                    except queue.Empty:
                        break
            if self.stop_event.is_set() or not self.profile.reconnect:
                break
            self.on_status(f"Reconectando em {delay}s…", False)
            if self.stop_event.wait(delay):
                break
            delay = min(delay*2, 60)
        self.on_status("Desconectado", False)

    def _pinned_socket(self, raw):
        p = self.profile
        pin = p.trusted_certificate
        pem = pin.get("pem") if isinstance(pin, dict) else None
        if not isinstance(pem, str) or not pem or pin != certificate_for(p, pem):
            raise ssl.SSLCertVerificationError("O certificado salvo não corresponde a este servidor e porta.")
        try:
            expected = ssl.PEM_cert_to_DER_cert(pem)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            # ZNC often issues a certificate for a local name instead of the public IP.
            # The exact approved leaf identifies this endpoint. Keep CERT_REQUIRED
            # and check the chain and dates against only that certificate.
            context.check_hostname = False
            context.load_verify_locations(cadata=pem)
            self.sock = context.wrap_socket(raw, server_hostname=p.host)
        except (ValueError, ssl.SSLError) as exc:
            raise ssl.SSLCertVerificationError(
                "O certificado salvo mudou, expirou ou é inválido. Confira com o administrador "
                "antes de removê-lo em Editar perfil."
            ) from exc
        if self.sock.getpeercert(binary_form=True) != expected:
            raise ssl.SSLCertVerificationError("O certificado recebido é diferente do autorizado.")

    def _secure_socket(self, raw):
        p = self.profile
        if p.trusted_certificate:
            self._pinned_socket(raw)
            return
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            self.sock = context.wrap_socket(raw, server_hostname=p.host)
            return
        except ssl.SSLCertVerificationError as exc:
            if getattr(exc, "verify_code", None) != 18 or not self.on_certificate or self.stop_event.is_set():
                raise
        # Fetch only the public leaf, without a single byte of IRC registration.
        # The connection used for this inspection is never reused.
        pem = ssl.get_server_certificate((p.host, p.port), timeout=12)
        if self.stop_event.is_set():
            return
        decision = queue.Queue(maxsize=1)
        self.on_certificate(pem, decision)
        while not self.stop_event.is_set():
            try:
                approved = decision.get(timeout=0.2)
            except queue.Empty:
                continue
            if not approved:
                raise ssl.SSLCertVerificationError("Certificado autoassinado não autorizado.")
            p.trusted_certificate = certificate_for(p, pem)
            self.sock = socket.create_connection((p.host, p.port), timeout=12)
            self._pinned_socket(self.sock)
            return

    def _session(self):
        p = self.profile
        if (self.password or self.sasl_password or self.nick_password or self.oper_password) and not p.tls:
            raise ValueError("Autenticação com senha requer TLS.")
        self.on_status("Conectando…", False)
        raw = socket.create_connection((p.host, p.port), timeout=12)
        self.sock = raw
        if self.stop_event.is_set():
            return
        if p.tls:
            self._secure_socket(raw)
        if self.stop_event.is_set():
            return
        self.sock.settimeout(0.25)
        self.connected = True
        def write(line):
            self.sock.sendall(pack(line))
        def end_cap():
            nonlocal cap_done
            if not cap_done:
                write("CAP END")
                cap_done = True
        cap_done = False
        caps = {}
        self.capabilities.clear()
        want = {"userhost-in-names", "batch", "server-time", "message-tags", "multi-prefix", "away-notify", "account-notify",
                "extended-join", "draft/oper-tag"}
        if p.sasl_user:
            want.add("sasl")
        write("CAP LS 302")
        if self.password:
            write("PASS :" + self.password)
        write("NICK " + atom(p.nick))
        write("USER " + atom(p.user) + " 0 * :" + p.realname)
        buf = b""
        joined = False
        sasl_done = False
        deadline = time.monotonic()+30
        while not self.stop_event.is_set():
            if not joined and time.monotonic() > deadline:
                raise ValueError("Tempo limite durante registro/CAP.")
            # Limit burst rate so user commands don't starve incoming data.
            for _ in range(4):
                try:
                    self.sock.sendall(self.pending.get_nowait())
                except queue.Empty:
                    break
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                return
            buf += chunk
            if len(buf) > 1024*1024:
                raise ValueError("Buffer IRC excedeu limite.")
            while b"\n" in buf and not self.stop_event.is_set():
                line, buf = buf.split(b"\n", 1)
                try:
                    m = parse(line.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                a = m.params
                if m.command == "PING":
                    write("PONG :" + (a[-1] if a else ""))
                    continue
                if m.command == "CAP" and len(a) >= 2:
                    sub = a[1].upper()
                    if sub == "LS":
                        for cap in a[-1].split():
                            key, _, val = cap.partition("=")
                            caps[key] = val
                        if len(a) > 3 and a[2] == "*":
                            continue
                        if p.sasl_user and ("sasl" not in caps or (caps["sasl"] and "PLAIN" not in caps["sasl"].split(","))):
                            raise ValueError("Rede não oferece SASL PLAIN.")
                        req = sorted(want & caps.keys())
                        if req:
                            write("CAP REQ :" + " ".join(req))
                        else:
                            end_cap()
                    elif sub == "ACK" and not cap_done:
                        self.capabilities.update(a[-1].split())
                        if p.sasl_user and "sasl" in a[-1].split():
                            write("AUTHENTICATE PLAIN")
                        elif p.sasl_user:
                            raise ValueError("SASL recusado.")
                        else:
                            end_cap()
                    elif sub == "NAK" and not cap_done:
                        if p.sasl_user:
                            raise ValueError("CAP/SASL recusado.")
                        end_cap()
                    continue
                if m.command == "AUTHENTICATE" and a and a[0] == "+" and p.sasl_user and not sasl_done:
                    payload = base64.b64encode(("\0"+p.sasl_user+"\0"+self.sasl_password).encode()).decode()
                    for i in range(0, len(payload), 400):
                        write("AUTHENTICATE " + payload[i:i+400])
                    if len(payload)%400 == 0:
                        write("AUTHENTICATE +")
                    continue
                if m.command in ("903", "907"):
                    sasl_done = True
                    end_cap()
                if m.command in ("902", "904", "905", "906"):
                    raise ValueError("Falha na autenticação SASL.")
                if m.command == "001" and not joined:
                    if p.sasl_user and not sasl_done:
                        raise ValueError("Registro sem confirmar SASL.")
                    joined = self.ready = True
                    if self.nick_password and p.identify_nick:
                        service = atom(p.services.get("ns", "NickServ"))
                        if service.startswith(("#", "&", "+", "!", "$", "*")) or "," in service:
                            raise ValueError("Destino inválido para a identificação no NickServ.")
                        write(f"PRIVMSG {service} :IDENTIFY {self.nick_password}")
                    if self.oper_password and p.auto_oper:
                        write(f"OPER {atom(p.oper_user)} {self.oper_password}")
                    self.on_status("Conectado via TLS" if p.tls else "Conectado sem TLS", True)
                    for channel in p.channels.replace(",", " ").split():
                        write("JOIN " + atom(channel))
                if m.command == "433" and not joined:
                    raise ValueError("Nickname ocupado; altere o perfil.")
                if m.command in ("464", "465") and not joined:
                    raise ValueError("Registro recusado pelo servidor.")
                self.on_message(m)
