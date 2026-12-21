#!/usr/bin/env bash
# Instala somente no ambiente virtual do usuário, sem sudo.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
check_python='import sqlite3, ssl, sys, venv; sys.exit(sys.version_info < (3, 10))'
if ! .venv/bin/python -c "$check_python" 2>/dev/null; then
    python=python3
    if ! "$python" -c "$check_python" 2>/dev/null; then
        python=/usr/bin/python3
        if ! "$python" -c "$check_python" 2>/dev/null; then
            printf 'É necessário Python 3.10+ com SQLite, SSL e venv.\n' >&2
            exit 1
        fi
    fi
    if [[ -d .venv ]]; then
        backup=$(mktemp -d .venv-anterior.XXXXXXXX)
        mv .venv "$backup/venv"
        printf 'Ambiente incompatível preservado em %s/venv.\n' "$backup"
    fi
    "$python" -m venv .venv
fi
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
chmod +x run.sh

apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$apps"
root=$(pwd -P)
# Exec tem dois níveis de escape, o do arquivo .desktop e o das aspas.
launcher=$(printf '%s/run.sh' "$root" | sed 's/["$`\\]/\\&/g; s/\\/\\\\/g; s/%/%%/g')
icon=$(printf '%s/nexusirc/nexusirc.svg' "$root" | sed 's/\\/\\\\/g')
cat > "$apps/nexusirc.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=NexusIRC
Comment=Cliente IRC para conversar em canais e no privado
Exec="$launcher"
Icon=$icon
Terminal=false
Categories=Network;IRCClient;
EOF

desktop=$(xdg-user-dir DESKTOP 2>/dev/null || true)
if [[ -z "$desktop" ]]; then
    desktop="$HOME/Desktop"
    if [[ -d "$HOME/Área de Trabalho" ]]; then desktop="$HOME/Área de Trabalho"; fi
fi
if [[ "${desktop%/}" != "${HOME%/}" ]]; then
    mkdir -p "$desktop"
    shortcut="$desktop/nexusirc.desktop"
    install -m 755 "$apps/nexusirc.desktop" "$shortcut"
    # Terminais de editores Snap podem apontar para módulos GIO incompatíveis.
    if ! env -u GIO_MODULE_DIR gio set "$shortcut" metadata::trusted true 2>/dev/null; then
        printf 'Se necessário, clique com o botão direito no atalho e selecione “Permitir iniciar”.\n'
    fi
    printf 'Atalho criado em %s\n' "$shortcut"
else
    printf 'Área de trabalho desativada nas configurações XDG.\n'
fi
printf 'Instalação concluída. Abra o NexusIRC pelo menu de aplicativos ou com ./run.sh\n'
