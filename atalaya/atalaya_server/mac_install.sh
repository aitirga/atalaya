#!/bin/sh
# Installs atalaya-mac on this Mac and pairs it with Atalaya (macs.py serves this file with its own address,
# a one-time code and the package's link filled in). Pasted into Terminal as
#   curl -fsSL 'http://homeassistant.local:8099/mac/install.sh?code=123456' | sh
set -eu

server='__SERVER__'
code='__CODE__'
package='__PACKAGE__'
label='com.aitirga.atalaya-mac'
plist="$HOME/Library/LaunchAgents/$label.plist"
domain="gui/$(id -u)"

echo 'Atalaya: instalando el control del Mac…'
PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
export PATH

# 1. uv, which installs Python and the program, only for this user.
if ! command -v uv >/dev/null 2>&1; then
    echo '  - Instalando uv (astral.sh)'
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi

# 2. The program, from Atalaya itself (the same version it expects).
echo '  - Instalando atalaya-mac'
uv tool install --quiet --force "$package"
program="$(uv tool dir --bin)/atalaya-mac"

# 3. Pair: the one-time code becomes this Mac's own key.
"$program" pair --server "$server" --code "$code"

# 4. Always on while you are signed in, and started again if it stops.
mkdir -p "$(dirname "$plist")"
cat >"$plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$label</string>
    <key>ProgramArguments</key><array><string>$program</string><string>run</string></array>
    <key>EnvironmentVariables</key>
    <dict><key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><true/>
    <key>ProcessType</key><string>Interactive</string>
    <key>LimitLoadToSessionType</key><string>Aqua</string>
</dict>
</plist>
EOF
launchctl bootout "$domain/$label" 2>/dev/null || true
# The old one may take a moment to be gone.
for _ in 1 2 3 4 5; do
    launchctl bootstrap "$domain" "$plist" 2>/dev/null && break
    sleep 1
done
launchctl print "$domain/$label" >/dev/null

echo ''
echo 'Listo: el Mac ya aparece en Atalaya (Casa > TV): «En el Mac» en Esports y Canales, y en los juegos.'
echo 'Se abre solo cada vez que inicias sesión en este Mac.'
if [ ! -d '/Applications/Google Chrome.app' ] && [ ! -d "$HOME/Applications/Google Chrome.app" ]; then
    echo 'Para ver vídeos en él falta Google Chrome: https://www.google.com/chrome/'
fi
