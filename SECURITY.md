# Security Policy

## Supported versions

Only the latest release on the `main` branch (and the newest tagged
release) receives security fixes. Older releases are not patched —
upgrade, then report.

## Reporting a vulnerability

Please **do not** open a public issue for security problems. This
integration drives a real fireplace over Bluetooth, so details such as
packet captures, pairing secrets (`controlSecret`, app id), and Bluetooth
addresses must never be posted publicly.

Instead, use GitHub's private vulnerability reporting:
<https://github.com/RoelSchlijper/ha-faber-ble/security/advisories/new>
(or the "Report a vulnerability" button under the repository's
**Security** tab, if enabled).

Include the Home Assistant and integration versions, a description of the
problem, and — if you must share logs — a diagnostics download
(Settings → Devices & services → Faber Fireplace → ⋮ → Download
diagnostics), which already redacts Bluetooth addresses and secrets.
Never attach an unredacted capture of pairing traffic.

This is a single-maintainer community project, so fixes are best-effort:
expect an acknowledgement within a few days and a fix or workaround as
soon as a safe one is available. Please allow reasonable time for a
release before disclosing publicly.

## Scope notes

- Secrets at rest: the per-client app id and pairing control secret are
  stored in the Home Assistant config entry. Anyone with access to your
  Home Assistant configuration (or its backups) can impersonate this
  client to the fireplace — protect Home Assistant accordingly.
- The BLE link itself is not bonded/encrypted at the Bluetooth layer;
  confidentiality rests on the controller's application-layer cipher
  documented in `custom_components/faber_ble/PROTOCOL.md`. Treat
  Bluetooth range as a trust boundary.
