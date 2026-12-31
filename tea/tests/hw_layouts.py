#!/usr/bin/env python3
"""Fake /sys trees shaped like the two computers Yutu is made for, for tests that read hardware.

Laid out the way the kernel shows them, with real-style symlinks:
  /sys/devices/pci0000:00/<bridge>/<function>          the PCI functions (vendor, device, class, boot_vga)
  /sys/bus/pci/devices/<function>  -> the function       every PCI function
  /sys/class/drm/cardN             -> <function>/drm/cardN   (+ cardN/device -> the function, connectors)
  /sys/class/power_supply, /sys/class/dmi/id, /sys/class/net

Machines (LAYOUTS):
  laptop-intel      hybrid laptop: built-in Intel GPU drives the screen, a current NVIDIA card for games,
                    battery, Intel Wi-Fi
  laptop-amd        the same laptop with a Ryzen processor (its built-in GPU shares a PCI slot with the
                    chipset's own AMD functions, vendor 0x1022)
  laptop-dgpu-only  the laptop with its firmware switch set to "graphics card only": no built-in GPU
  laptop-no-driver  hybrid laptop on the live USB before any NVIDIA driver: the card has no drm entry yet
                    and the firmware's simple frame buffer is card0
  desktop-nvidia    AM5 workstation board: Ryzen built-in GPU (on) + a current NVIDIA card with the monitor,
                    no battery but a wireless game pad's battery (scope Device), Wi-Fi 7 card, two wired ports
  desktop-radeon    the same board with an AMD card (behind its own PCIe switch, as these cards are)
  desktop-two-cards NVIDIA card in the first slot without a monitor, AMD card in the second slot with it
Numbers are taken from real cards of each kind; only what Yutu reads is filled in."""

import os

PROART = "ProArt X870E-CREATOR WIFI"


def _w(root, path, text):
    full = root + path
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(text + "\n")


def _link(root, target, name):
    full = root + name
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if not os.path.lexists(full):
        os.symlink(root + target, full)


class Machine:
    def __init__(self, root):
        self.root = root
        self.card = 0

    def pci(self, path, vendor, device, cls, boot_vga=None):
        """path = /sys/devices/pci0000:00/.../0000:BB:DD.F"""
        r = self.root
        _w(r, path + "/vendor", vendor)
        _w(r, path + "/device", device)
        _w(r, path + "/class", cls)
        if boot_vga is not None:
            _w(r, path + "/boot_vga", "1" if boot_vga else "0")
        _link(r, path, "/sys/bus/pci/devices/" + path.rsplit("/", 1)[1])
        return path

    def drm(self, dev, connectors=(), pm_control="auto", pm_status="active", vram=None):
        """A drm card for PCI function dev; connectors = [(name, "connected"|"disconnected")]."""
        name = "card%d" % self.card
        self.card += 1
        cdir = dev + "/drm/" + name
        os.makedirs(self.root + cdir, exist_ok=True)
        _link(self.root, dev, cdir + "/device")
        _link(self.root, cdir, "/sys/class/drm/" + name)
        for conn, status in connectors:
            _w(self.root, "%s/%s-%s/status" % (cdir, name, conn), status)
        _w(self.root, dev + "/power/control", pm_control)
        _w(self.root, dev + "/power/runtime_status", pm_status)
        if vram is not None:
            _w(self.root, dev + "/mem_info_vram_total", str(vram))
        return name

    def simple_framebuffer(self):
        """The firmware's frame buffer (simpledrm) before a real GPU driver: no vendor, not on PCI."""
        name = "card%d" % self.card
        self.card += 1
        dev = "/sys/devices/platform/simple-framebuffer.0"
        cdir = dev + "/drm/" + name
        os.makedirs(self.root + cdir, exist_ok=True)
        _link(self.root, dev, cdir + "/device")
        _link(self.root, cdir, "/sys/class/drm/" + name)

    def supply(self, name, **attrs):
        for k, v in attrs.items():
            _w(self.root, "/sys/class/power_supply/%s/%s" % (name, k), str(v))

    def dmi(self, chassis, sys_vendor, product, board):
        for k, v in (("chassis_type", chassis), ("sys_vendor", sys_vendor), ("product_name", product),
                     ("board_vendor", sys_vendor), ("board_name", board)):
            _w(self.root, "/sys/class/dmi/id/" + k, v)

    def net(self, name, wireless=False):
        os.makedirs(self.root + "/sys/class/net/" + name, exist_ok=True)
        if wireless:
            os.makedirs(self.root + "/sys/class/net/%s/wireless" % name, exist_ok=True)


GIB = 1024 ** 3
B = "/sys/devices/pci0000:00"


def _ryzen_igpu(m, slot, device, connectors=(), drm=True, vram=512 * 1024 ** 2):
    """Ryzen built-in GPU: its PCI slot also holds AMD chipset functions (security processor, USB, audio)."""
    base = "%s/0000:00:08.1/0000:%s" % (B, slot)
    dev = m.pci(base + ".0", "0x1002", device, "0x030000", boot_vga=False)
    m.pci(base + ".1", "0x1002", "0x1640", "0x040300")        # HDMI audio
    m.pci(base + ".2", "0x1022", "0x15c7", "0x108000")        # security processor
    m.pci(base + ".3", "0x1022", "0x15b6", "0x0c0330")        # USB
    m.pci(base + ".4", "0x1022", "0x15b7", "0x0c0330")
    m.pci(base + ".6", "0x1022", "0x15e3", "0x040300")        # audio
    if drm:
        m.drm(dev, connectors, vram=vram)
    return dev


def laptop(m, cpu="intel", igpu=True, driver=True):
    m.dmi("10", "Laptop Maker", "Gaming Laptop 16", "8A14")
    m.supply("BAT0", type="Battery", present=1, status="Discharging", capacity=80)
    m.supply("ACAD", type="Mains", online=0)
    m.supply("hidpp_battery_0", type="Battery", scope="Device", status="Discharging", capacity=60)
    m.net("wlo1", wireless=True)
    if not driver:
        m.simple_framebuffer()
    if igpu:
        if cpu == "intel":
            dev = m.pci(B + "/0000:00:02.0", "0x8086", "0xa788", "0x030000", boot_vga=True)
            m.drm(dev, [("eDP-1", "connected")])
        else:
            _ryzen_igpu(m, "c4:00", "0x15bf", [("eDP-1", "connected")])
            # the Ryzen laptop's firmware starts on the built-in GPU
            _w(m.root, B + "/0000:00:08.1/0000:c4:00.0/boot_vga", "1")
    nv = m.pci(B + "/0000:00:01.0/0000:01:00.0", "0x10de", "0x2860" if cpu == "intel" else "0x28a0", "0x030000",
               boot_vga=not igpu)
    m.pci(B + "/0000:00:01.0/0000:01:00.1", "0x10de", "0x22be", "0x040300")
    if driver:
        conns = [("eDP-2", "connected")] if not igpu else [("HDMI-A-1", "disconnected"), ("DP-1", "disconnected")]
        m.drm(nv, conns, pm_control="auto", pm_status="suspended" if igpu else "active", vram=8 * GIB)
    return m


def desktop(m, cards=("nvidia",), monitor_on=0, igpu=True):
    m.dmi("3", "Board Maker", "System Product Name", PROART)
    m.supply("hid-00:11:22:33:44:55-battery", type="Battery", scope="Device", status="Discharging", capacity=15)
    m.net("wlp9s0", wireless=True)
    m.net("enp10s0")
    m.net("enp11s0")
    # first card: CPU lanes (00:01.1); second card: the second x16 slot (00:01.2)
    slots = [("0000:00:01.1", "01"), ("0000:00:01.2", "05")]
    for i, kind in enumerate(cards):
        bridge, bus = slots[i]
        conns = [("DP-1", "connected" if i == monitor_on else "disconnected"), ("HDMI-A-1", "disconnected")]
        if kind == "nvidia":
            dev = m.pci("%s/%s/0000:%s:00.0" % (B, bridge, bus), "0x10de", "0x2684", "0x030000",
                        boot_vga=i == monitor_on)
            m.pci("%s/%s/0000:%s:00.1" % (B, bridge, bus), "0x10de", "0x22ba", "0x040300")
            m.drm(dev, conns, pm_control="on", vram=24 * GIB)
        else:
            # AMD cards sit behind their own PCIe switch: upstream and downstream port, then the GPU
            up = "%s/%s/0000:%s:00.0" % (B, bridge, bus)
            m.pci(up, "0x1002", "0x1478", "0x060400")
            down = "%s/0000:%02x:00.0" % (up, int(bus, 16) + 1)
            m.pci(down, "0x1002", "0x1479", "0x060400")
            gbus = "%02x" % (int(bus, 16) + 2)
            dev = m.pci("%s/0000:%s:00.0" % (down, gbus), "0x1002", "0x744c", "0x030000", boot_vga=i == monitor_on)
            m.pci("%s/0000:%s:00.1" % (down, gbus), "0x1002", "0xab30", "0x040300")
            m.drm(dev, conns, vram=24 * GIB)
    if igpu:
        _ryzen_igpu(m, "7c:00", "0x13c0", [("HDMI-A-2", "disconnected")])
    return m


LAYOUTS = {
    "laptop-intel": lambda m: laptop(m, "intel"),
    "laptop-amd": lambda m: laptop(m, "amd"),
    "laptop-dgpu-only": lambda m: laptop(m, "intel", igpu=False),
    "laptop-no-driver": lambda m: laptop(m, "intel", driver=False),
    "desktop-nvidia": lambda m: desktop(m, ("nvidia",)),
    "desktop-radeon": lambda m: desktop(m, ("amd",)),
    "desktop-two-cards": lambda m: desktop(m, ("nvidia", "amd"), monitor_on=1),
}


def build(root, name):
    """Write machine `name` under root (root + "/sys/..."). Returns the Machine."""
    m = Machine(root)
    LAYOUTS[name](m)
    return m
