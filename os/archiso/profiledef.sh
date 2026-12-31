#!/usr/bin/env bash
# shellcheck disable=SC2034
#
# Yutu (Jade Rabbit) archiso profile.
# Derived from the official archiso "releng" profile (GPL-3.0-or-later,
# see LICENSE-archiso-GPL-3.0.txt). x86_64 only: Steam, multilib and
# the lib32 graphics stack do not exist for other architectures.

iso_name="yutu"
iso_label="YUTU_$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y%m)"
iso_publisher="Yutu Project"
iso_application="Yutu (Jade Rabbit) live/install medium"
iso_version="$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y.%m.%d)"
install_dir="yutu"
bootmodes=('bios.syslinux'
           'uefi.systemd-boot')
pacman_conf="pacman.conf"
airootfs_image_type="squashfs"
# zstd instead of xz (16 Dec 2026): files unpack several times faster, so the live
# system starts apps sooner and the build packs faster; the ISO grows a little.
# Options: mksquashfs(1) "-comp zstd", "-Xcompression-level" 1-22.
airootfs_image_tool_options=('-comp' 'zstd' '-Xcompression-level' '19' '-b' '1M')
bootstrap_tarball_compression=('zstd' '-c' '-T0' '--auto-threads=logical' '--long' '-19')
# "quiet splash" is written straight into the main boot entries (not here),
# so the screen-reader and "safe start" entries stay verbose and Plymouth-free.
# Every live entry also carries rootdelay=60: large USB 3 drives can take more
# than the default 10 s to appear (HP Omen first run, 17 Dec 2026).
file_permissions=(
  ["/etc/shadow"]="0:0:400"
  ["/etc/gshadow"]="0:0:400"
  ["/etc/sudoers.d"]="0:0:750"
  ["/etc/sudoers.d/10-yutu-live"]="0:0:440"
  ["/root"]="0:0:750"
  ["/root/.automated_script.sh"]="0:0:755"
  ["/root/.gnupg"]="0:0:700"
  ["/usr/local/bin/choose-mirror"]="0:0:755"
  ["/usr/local/bin/Installation_guide"]="0:0:755"
  ["/usr/local/bin/livecd-sound"]="0:0:755"
  ["/usr/local/bin/yutu-install"]="0:0:755"
)
# os/build.sh appends more file_permissions entries below this line
# (one for every executable it copies in from branding/, desktop/ and tea/).
