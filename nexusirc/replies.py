"""Present server replies while keeping network-specific explanations intact."""

from datetime import datetime


LABELS = {}
for label, codes in (
    ("Conexão", "001 002 003 004 005 396 900"),
    ("Usuários na rede", "251 252 253 254 255 265 266"),
    ("Mensagem do dia", "372 375 376 422"),
    ("Ajuda", "290 292 704 705 706"),
    ("Estatísticas", "211 213 216 219 223 243 244 249"),
    ("Modos de usuário", "008 221"),
    ("Operador da rede", "381 386 387"),
    ("WHO", "352 354 315"),
    ("WHOWAS", "314 369"),
    ("Informações do usuário", "276 299 301 307 308 309 310 311 312 313 317 318 319 320 330 335 338 344 350 378 379 569 671"),
    ("Lista de canais", "321 322 323"),
    ("Monitor de nicks", "600 601 603 604 605 606 730 731 732 733"),
    ("Informações do servidor", "351 364 365 374 380 382 391"),
    ("Tente novamente mais tarde", "263"),
    ("Servidor", "264"),
    ("Criação do canal", "329"),
    ("Lista de convites", "336"),
    ("Informações do canal", "328"),
    ("Monitor de nicks", "602"),
    ("Redirecionamento de canal", "470"),
    ("Canal cheio", "471"),
    ("Comando desconhecido", "421"),
    ("Operação não permitida", "404 442 443 447 451 462 485 502"),
    ("Parâmetros insuficientes", "461"),
    ("Modo desconhecido", "472 501"),
    ("Nick em uso", "433"),
    ("Nick indisponível", "401"),
    ("Canal inexistente", "403"),
    ("Canal somente por convite", "473"),
    ("Entrada bloqueada por ban", "474"),
    ("Chave de canal incorreta", "475"),
    ("Permissão insuficiente", "481 482"),
):
    LABELS.update(dict.fromkeys(codes.split(), label))


def reply_text(code, params):
    if code == "PONG":
        return "Resposta ao PING · " + " ".join(params)
    if not code.isdecimal():
        return " ".join((code, *params))
    fields = params[1:]
    if code in ("329", "223") and len(fields) >= 2 and fields[1].isdecimal():
        try:
            stamp = datetime.fromtimestamp(int(fields[1])).strftime("%d/%m/%Y %H:%M")
        except (ValueError, OSError, OverflowError):
            pass
        else:
            fields = (fields[0], stamp, *fields[2:])
    if code in ("730", "731") and fields:
        state = "online" if code == "730" else "offline"
        return f"Monitor · {', '.join(fields[-1].split(','))} · {state}"
    if code == "322" and len(fields) >= 3:
        return f"{fields[0]} · {fields[1]} usuários · {fields[2]}"
    if code == "314" and len(fields) >= 5:
        return f"WHOWAS · {fields[0]} ({fields[1]}@{fields[2]}) · {fields[-1]}"
    if code == "341" and len(fields) >= 2:
        return f"Convite enviado a {fields[0]} para entrar em {fields[1]}"
    if code == "352" and len(fields) >= 7:
        channel, user, host, server, nick, flags, info = fields[:7]
        return f"WHO · {nick} ({user}@{host}) em {channel} · {server} · {flags} · {info}"
    label = LABELS.get(code, "Erro" if code.startswith(("4", "5")) else "Resposta da rede")
    heading = f"{label} ({code})"
    return heading + (" · " + " ".join(fields) if fields else "")
