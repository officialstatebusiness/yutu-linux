Yutu: user units switched on for everyone (systemctl --global enable).
basic.target.wants/systemd-tmpfiles-setup.service
  The base system's user preset says "enable", but presets are not applied to user units when the
  image is built, so it stayed off. Without it the user-tmpfiles.d rules never run, and
  Askaroo's sandboxed service could not write ~/.cache/askaroo or ~/.local/state/askaroo
  (found on the booted ISO, 15 Dec 2026: read-only errors, font and shader caches rebuilt).
