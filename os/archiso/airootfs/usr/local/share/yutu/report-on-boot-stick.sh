# shellcheck shell=sh
# report-on-boot-stick.sh DEVICE - Yutu live ISO only.
# Exit 0 when DEVICE (for example /dev/sdb3) is a partition of the disk Yutu started from,
# else 1. Run with /bin/sh (it needs no execute bit) by /etc/polkit-1/rules.d/49-yutu-report.rules,
# as the polkitd user inside polkit's sandbox, so it reads only /proc, /sys and /run/udev (not /dev).
#
# The start-up disk is the disk under /run/archiso/bootmnt (the ISO, mounted as the whole disk, as
# partition 1 or by /dev/disk/by-uuid), else (copytoram, nothing mounted) the disk whose iso9660 UUID
# is the archisosearchuuid= of the kernel command line, found in udev's database (only when exactly one
# disk carries it).
# Cost: runs only when the live user mounts a FAT partition labelled YUTUREPORTS; a few file reads.

R=${YUTU_TEST_ROOT:-}            # tests only: a fake root holding proc/, sys/ and run/

name=${1##*/}
case $name in ''|*[!A-Za-z0-9_-]*) exit 1 ;; esac

# disk_of NAME: kernel name of the disk that holds NAME (NAME itself when it is a whole disk).
disk_of() {
    [ -e "$R/sys/class/block/$1" ] || return 1
    if [ -e "$R/sys/class/block/$1/partition" ]; then
        p=$(readlink -f "$R/sys/class/block/$1") || return 1
        p=${p%/*}
        printf '%s\n' "${p##*/}"
    else
        printf '%s\n' "$1"
    fi
}

[ -e "$R/sys/class/block/$name/partition" ] || exit 1
disk=$(disk_of "$name") || exit 1
[ -n "$disk" ] || exit 1

boot=""
# /proc/self/mountinfo: field 5 is the mount point; after " - " come the type and the source.
src=$(awk '$5 == "/run/archiso/bootmnt" { for (i = 6; i <= NF; i++) if ($i == "-") { print $(i + 2); exit } }' \
      "$R/proc/self/mountinfo" 2>/dev/null)
uuid=""
case $src in
    /dev/disk/by-uuid/*) uuid=${src##*/} ;;      # polkit's sandbox has no /dev/disk links to follow
    /dev/*/*) ;;
    /dev/*) boot=$(disk_of "${src##*/}") ;;
esac

if [ -z "$boot" ]; then
    [ -n "$uuid" ] || uuid=$(tr ' ' '\n' < "$R/proc/cmdline" 2>/dev/null | sed -n 's/^archisosearchuuid=//p' | head -n 1)
    case $uuid in ''|*[!A-Za-z0-9-]*) uuid="" ;; esac
    if [ -n "$uuid" ]; then
        # Every disk that carries this ISO (the disk and its partition 1 count once). The answer is
        # used only when exactly one disk does: with the same ISO on a disc, a loop device or a
        # second stick there is no telling which one Yutu started from, so the answer is no.
        disks=" "
        for f in "$R"/run/udev/data/b*:*; do
            [ -f "$f" ] || continue
            grep -qx "E:ID_FS_TYPE=iso9660" "$f" || continue
            grep -qx "E:ID_FS_UUID=$uuid" "$f" || continue
            mm=${f##*/b}
            l=$(readlink -f "$R/sys/dev/block/$mm") || continue
            d=$(disk_of "${l##*/}") || continue
            case $disks in *" $d "*) ;; *) disks="$disks$d " ;; esac
        done
        # shellcheck disable=SC2086  # split on purpose: one word per disk found, counted next
        set -- $disks
        [ $# -eq 1 ] && boot=$1
    fi
fi

[ -n "$boot" ] && [ "$boot" = "$disk" ]
