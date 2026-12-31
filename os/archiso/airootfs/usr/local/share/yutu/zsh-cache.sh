#!/bin/sh
# Yutu ISO build only (run by /etc/pacman.d/hooks/yutu-zsh-cache.hook, which is removed from the image):
#  1. a zsh completion index made by an interactive shell with the system zsh setup (/etc/zsh/zshrc) and
#     Yutu's ~/.zshrc.pre, exactly as a user's first Terminal would make it, copied to /etc/skel and to the
#     homes of the users in /etc/passwd (uid 1000 and up; the ISO build made those homes from /etc/skel
#     before the packages were installed, so they do not get it from /etc/skel);
#  2. /etc/zsh/zshrc compiled to /etc/zsh/zshrc.zwc, which zsh reads instead while it is newer than the
#     file (an update of the setup package makes the file newer, and zsh goes back to reading it).
# Every step may fail without stopping the build: zsh then simply works as it did before.
# YUTU_ZSH_CACHE_ROOT: a folder standing in for /; YUTU_ZSH_CACHE_MIN_UID: lowest user id (tests only).
R=${YUTU_ZSH_CACHE_ROOT:-}
MIN=${YUTU_ZSH_CACHE_MIN_UID:-1000}
T=$(mktemp -d /tmp/yutu-zsh-cache.XXXXXX) || exit 0
for f in .zshenv .zshrc.pre .zshrc; do [ -f "$R/etc/skel/$f" ] && cp "$R/etc/skel/$f" "$T/"; done
HOME=$T ZDOTDIR=$T YUTU_ZSH_EAGER_COMPINIT=1 zsh -i -c exit </dev/null >/dev/null 2>&1
if [ -s "$T/.zcompdump" ] && grep -q '^#files: [0-9]' "$T/.zcompdump"; then
    install -m 0644 "$T/.zcompdump" "$R/etc/skel/.zcompdump"
    while IFS=: read -r name _ uid gid _ home _; do
        case $uid in ''|*[!0-9]*) continue ;; esac
        [ "$uid" -ge "$MIN" ] && [ "$uid" -lt 60000 ] && [ -d "$R$home" ] && [ -f "$R$home/.zshrc.pre" ] || continue
        install -o "$uid" -g "$gid" -m 0644 "$T/.zcompdump" "$R$home/.zcompdump"
        echo "zsh completion index for $name ($(sed -n 's/^#files: \([0-9]*\).*/\1/p' "$T/.zcompdump") files)"
    done < "$R/etc/passwd"
else
    echo "zsh completion index not made; shells build it themselves as before"
fi
rm -rf "$T"
[ -f "$R/etc/zsh/zshrc" ] && zsh -fc 'zcompile "$1"' zsh "$R/etc/zsh/zshrc" 2>/dev/null && echo "compiled /etc/zsh/zshrc"
exit 0
