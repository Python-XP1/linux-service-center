# Linux Service Center for Debian

This development package installs the supported runtime under:

`/usr/lib/linux-service-center`

and provides:

- `/usr/bin/linux-service-center`
- `/usr/bin/linux-service-center-cli`

Per-user configuration remains under `$XDG_CONFIG_HOME/linux-service-center/`,
or `~/.config/linux-service-center/` when the XDG override is not a valid
absolute path.

The package intentionally does **not** ship repository-local `services.json`,
`settings.json` or `favorites.json`. It also excludes tests, screenshots,
legacy implementations and developer-tool caches from the runtime payload.

Pillow is recommended for high-quality logo rendering. pydbus/PyGObject are
optional; when the native D-Bus stack is unavailable, supported read-only
discovery falls back to systemctl.
