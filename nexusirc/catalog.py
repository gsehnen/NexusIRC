"""Command templates. Availability depends on loaded modules and privileges."""
# label, example/placeholder, sensitive, confirmation
def cmd(name, syntax="", secret=False, confirm=False):
    return (name, syntax, secret, confirm)

OPER_CATALOG = {
    "Autenticação e diagnóstico": [
        cmd("OPER","OPER <usuario> <senha>",True),
        cmd("WHOIS","WHOIS <nick>"),cmd("WHO","WHO <mask|canal>"),
        cmd("WHOWAS","WHOWAS <nick>"),cmd("STATS","STATS <letra>"),
        cmd("MAP","MAP"),cmd("LINKS","LINKS"),cmd("LUSERS","LUSERS"),
        cmd("VERSION","VERSION"),cmd("MOTD","MOTD"),cmd("TIME","TIME"),
        cmd("TRACE","TRACE [servidor]"),cmd("MODULE","MODULE"),
        cmd("Snomask U6","MODE <meu_nick> +s +bcfksS"),
        cmd("DEOPER","MODE <meu_nick> -o",False,True),
    ],
    "Moderação de usuários": [
        cmd("KILL","KILL <nick> :<motivo>",False,True),
        cmd("KLINE","KLINE <user@host> <tempo> :<motivo>",False,True),
        cmd("GLINE","GLINE <user@host> <tempo> :<motivo>",False,True),
        cmd("ZLINE","ZLINE <*@ip> <tempo> :<motivo>",False,True),
        cmd("GZLINE","GZLINE <*@ip> <tempo> :<motivo>",False,True),
        cmd("SHUN","SHUN <user@host> <tempo> :<motivo>",False,True),
        cmd("TEMPSHUN","TEMPSHUN <nick> :<motivo>",False,True),
        cmd("Remover KLINE","KLINE -<user@host>",False,True),
        cmd("Remover GLINE","GLINE -<user@host>",False,True),
        cmd("Remover ZLINE","ZLINE -<*@ip>",False,True),
        cmd("Remover GZLINE","GZLINE -<*@ip>",False,True),
        cmd("Remover SHUN","SHUN -<user@host>",False,True),
        cmd("CHGHOST","CHGHOST <nick> <host>",False,True),
        cmd("CHGIDENT","CHGIDENT <nick> <ident>",False,True),
        cmd("CHGNAME","CHGNAME <nick> :<nome>",False,True),
    ],
    "Canais": [
        cmd("SAJOIN","SAJOIN <nick> <canal>",False,True),
        cmd("SAPART","SAPART <nick> <canal>",False,True),
        cmd("SAMODE","SAMODE <canal> <modo>",False,True),
    ],
    "Administração do servidor": [
        cmd("SPAMFILTER (ajuda)","SPAMFILTER"),
        cmd("RMTKL (ajuda)","RMTKL"),
        cmd("SPAMFILTER","SPAMFILTER <parametros conforme HELP>",False,True),
        cmd("WALLOPS","WALLOPS :<mensagem>",False,True),
        cmd("GLOBOPS","GLOBOPS :<mensagem>",False,True),
        cmd("REHASH","REHASH",False,True),
        cmd("CONNECT","CONNECT <servidor>",False,True),
        cmd("SQUIT","SQUIT <servidor> :<motivo>",False,True),
        cmd("RESTART","RESTART <senha se exigida> :<motivo>",True,True),
        cmd("DIE","DIE <senha se exigida> :<motivo>",True,True),
    ]
}

def classify(line: str, service_names):
    """Detect commands where local echo or accidental execution is risky."""
    verb, _, args = line.partition(" ")
    verb = verb.upper()
    service = False
    if verb in ("PRIVMSG","NOTICE"):
        dest = args.split(" ",1)[0].casefold()
        service = dest in {x.casefold() for x in service_names} or dest.startswith("*")
    sensitive = service or verb.lower() in {x.casefold() for x in service_names} or verb in {"PASS","OPER","AUTHENTICATE","SASL","RESTART","DIE","ZNC"}
    impact = verb in {"KILL","KLINE","GLINE","ZLINE","GZLINE","SHUN","TEMPSHUN","RMTKL","SPAMFILTER",
                      "SAJOIN","SAPART","SAMODE","CHGHOST","CHGIDENT","CHGNAME","REHASH","RESTART","DIE",
                      "SQUIT","CONNECT","WALLOPS","GLOBOPS"}
    if service:
        action = args.partition(" :")[2].split()
        impact |= bool(action and action[0].upper() not in {
            "HELP","INFO","LIST","STATUS","ALIST","IDENTIFY","READ","CHECK","BOTLIST","WAITING","STATS",
            "CHANLIST","USERLIST","MODINFO","MODLIST","VALIDATE"})
    return sensitive, impact
