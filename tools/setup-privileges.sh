#!/bin/bash
# Устанавливает системную часть и разрешает управление VPN пользователю установки.
set -euo pipefail

root_dir="$(cd "$(dirname "$0")/.." && pwd)"
engine="${1:-$root_dir/sing-box}"
if (( EUID != 0 )); then
    exec sudo -- "$root_dir/tools/setup-privileges.sh" "$engine"
fi
: "${SUDO_UID:?Запустите установщик из учётной записи владельца CyberX VPN.}"
[[ $SUDO_UID != 0 ]] || { echo "Для установки нужна учётная запись пользователя." >&2; exit 1; }

PATH=/usr/sbin:/usr/bin:/sbin:/bin
system_dir=/usr/local/lib/cyberx-vpn
state=/run/cyberx-vpn
policy=/usr/share/polkit-1/actions/org.cyberx.vpn.policy
rule=/etc/polkit-1/rules.d/49-cyberx-vpn.rules
[[ -f "$engine" && -d ${rule%/*} && -d ${policy%/*} ]] || {
    echo "Проверьте наличие sing-box и пакетов pkexec и polkitd." >&2; exit 1;
}

# Согласуем обновление с запуском и остановкой туннеля.
install -d -o root -g root -m700 "$state"
exec 9>"$state/lock"
flock -w 20 9 || { echo "Помощник VPN занят. Повторите установку." >&2; exit 1; }
if ip link show cyberx0 >/dev/null 2>&1; then
    pid=$(cat "$state/pid" 2>/dev/null || true)
    if [[ ! $pid =~ ^[1-9][0-9]*$ || $(readlink "/proc/$pid/exe") != "$system_dir/sing-box" ]] ||
        ! cmp -s "$engine" "$system_dir/sing-box"; then
        echo "Отключите VPN перед заменой его работающего движка." >&2; exit 1
    fi
fi

install -d -o root -g root -m755 "$system_dir" "$system_dir/cyberx_vpn"
stage=$(mktemp -d "$system_dir/.setup.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT

# Используем rename, чтобы новые вызовы всегда видели целый файл.
# Тот же работающий бинарник должен сохранить inode для проверки PID помощником.
if ! cmp -s "$engine" "$system_dir/sing-box"; then
    install -m755 "$engine" "$stage/sing-box"
    mv -fT "$stage/sing-box" "$system_dir/sing-box"
fi
for module in __init__ routing configgen validated_config; do
    install -m644 "$root_dir/cyberx_vpn/$module.py" "$stage/$module.py"
    mv -fT "$stage/$module.py" "$system_dir/cyberx_vpn/$module.py"
done
install -m755 "$root_dir/helper.sh" "$stage/vpn-control"
mv -fT "$stage/vpn-control" "$system_dir/vpn-control"
# Поддержка старой команды аварийной остановки. Правила polkit привязаны к vpn-control.
printf '#!/bin/sh\nexec /usr/local/lib/cyberx-vpn/vpn-control "$@"\n' > "$stage/helper.sh"
chmod 755 "$stage/helper.sh"
mv -fT "$stage/helper.sh" "$system_dir/helper.sh"

user_js=$(/usr/bin/python3 -I -S -c 'import json, pwd, sys; print(json.dumps(pwd.getpwuid(int(sys.argv[1])).pw_name))' "$SUDO_UID")
cat > "$stage/owner.rules" <<RULE
polkit.addRule(function(action, subject) {
    if ((action.id === "org.cyberx.vpn.connect" || action.id === "org.cyberx.vpn.disconnect") &&
        action.lookup("user") === "root" && subject.user === $user_js) {
        return polkit.Result.YES;
    }
});
RULE

# Публикуем разрешение после установки контроллера и проверки его входных данных.
install -m644 "$root_dir/tools/polkit/org.cyberx.vpn.policy" "$policy.tmp"
mv -fT "$policy.tmp" "$policy"
install -m644 "$stage/owner.rules" "$rule.tmp"
mv -fT "$rule.tmp" "$rule"
rm -f /etc/sudoers.d/cyberx-vpn
echo "Подключение и отключение CyberX VPN разрешены пользователю $(id -nu "$SUDO_UID")."
