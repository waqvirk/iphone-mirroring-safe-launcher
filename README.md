# iPhone Mirroring Safe Launcher

A technical safety experiment for launching iPhone Mirroring with a temporary,
verified, and automatically restored eligibility patch.

## Problem

Some iPhone Mirroring setups fail eligibility checks before Apple's app starts.
Existing workaround scripts often keep modifying the eligibility database or use
persistent background services.

## Approach

This tool applies the eligibility patch only long enough to start Apple's app,
then restores the original file bytes and metadata.

"Safe" here means the implementation is designed to be temporary, backed up,
validated, and reversible. It does not mean the experiment is risk-free.

For the detailed safety model and tradeoffs, see [APPROACH.md](APPROACH.md).

## Status

This is a technical safety experiment for advanced macOS users and developers
who are comfortable reading the code, running commands with `sudo`, and
recovering from failed local system-file experiments.

It depends on unsupported macOS internals and may stop working after any macOS
update. Tested locally on macOS 26.5.1 (build 25F80). Other macOS versions may
behave differently.

This project is not affiliated with or endorsed by Apple.

## What This Does Not Do

- Does not disable SIP
- Does not install a LaunchDaemon
- Does not run at startup
- Does not run a background loop
- Does not download or execute remote code
- Does not leave the eligibility patch active after launch
- Does not change Apple Account, App Store, iCloud, or device-region settings

## Requirements

- macOS with `/System/Applications/iPhone Mirroring.app`
- Python 3.11 or newer
- Administrator password for `sudo`
- Full Disk Access for the terminal app that runs the tool

The terminal app used to run this tool needs Full Disk Access while testing:
System Settings -> Privacy & Security -> Full Disk Access.

You can remove that permission again when you are done. If you use the tool
later, macOS may require you to grant it again.

## Usage

### Normal Launch Flow

Run from this repository:

```sh
sudo python3 eligibility_tool.py launch
```

Type `LAUNCH` when prompted. The tool makes a verified backup, applies and locks
the three-value patch, launches Apple's app, waits three seconds, then removes
the lock and restores the original bytes.

A cold launch requires administrator authentication through `sudo`. If iPhone
Mirroring is already running, the optional launcher only brings Apple's app
forward.

Manual commands are shown without `--yes` so the tool asks for confirmation.
The optional launcher template passes `--yes` because it is intended as a
deliberate shortcut after setup.

### Optional Dock Launcher

The repository includes `terminal_launcher.applescript.template` as a readable
launcher wrapper. It opens Terminal and runs the same CLI command.

Before compiling the AppleScript, replace `__PROJECT_PATH__` with the absolute
path to your local checkout. The generated `.app` bundle is not committed
because it is machine-specific.

## Compatibility Note

This tool only changes local macOS eligibility values during app startup. It
does not change Apple Account, iCloud, App Store, or device-region settings.

This was tested in an EU-region setup where iPhone Mirroring did not start with
the default eligibility state.

In the tested setup, the paired iPhone needed a non-EU Apple Account signed in
for App Store purchases/media. The iPhone's main iCloud account and overall
device region did not need to be changed.

This behavior is based on local testing and may change if Apple changes the
eligibility checks.

## Data and Privacy

This tool runs locally. It does not collect analytics, send network requests,
upload files, or download remote code. Backups are written to the local backup
directory and are ignored by git.

Backups are written to `./backups/` by default. To store them elsewhere, set
`IPHONE_MIRRORING_BACKUP_DIR`.

## Advanced Manual Flow

Manual patching is available for inspection and recovery testing. Prefer
`launch` for normal use because it restores automatically.

Inspect the current values:

```sh
sudo python3 eligibility_tool.py status
```

Create a verified backup:

```sh
sudo python3 eligibility_tool.py backup
```

Apply the temporary eligibility values manually:

```sh
sudo python3 eligibility_tool.py patch
```

On macOS versions where `eligibilityd` immediately restores the old values, a
controlled test can add the reversible user-immutable flag:

```sh
sudo python3 eligibility_tool.py patch --lock
```

Open Apple's app:

```sh
open "/System/Applications/iPhone Mirroring.app"
```

Remove only the immutable flag:

```sh
sudo python3 eligibility_tool.py unlock
```

Restore from the backup path printed by `patch` or `launch`:

```sh
sudo python3 eligibility_tool.py restore backups/eligibility-TIMESTAMP.plist
```

Use `unlock` before restore if the immutable flag is still active. Restore
creates a safety backup of the current state before changing anything.

List and checksum-check local backups:

```sh
sudo python3 eligibility_tool.py backups
```

## Scope and Responsibility

The temporary eligibility patch only changes these keys inside
`OS_ELIGIBILITY_DOMAIN_IRON` in
`/private/var/db/os_eligibility/eligibility.plist`:

- `os_eligibility_answer_t` to `4`
- `status.OS_ELIGIBILITY_INPUT_COUNTRY_BILLING` to `3`
- `status.OS_ELIGIBILITY_INPUT_COUNTRY_LOCATION` to `3`

This project interacts with unsupported macOS internals and may conflict with
Apple's intended regional availability checks. It is provided for local testing
and research. Review the code before running it and accept the risk yourself.

Keep SIP enabled.

## Tests

Run the local unit tests:

```sh
python3 -m unittest discover -v
```

The tests cover pure plist patching and early validation behavior. They do not
touch the real macOS eligibility database.

## Attribution

This project is informed by
[Pauli1Go/iphone-mirroring-eu-enabler](https://github.com/Pauli1Go/iphone-mirroring-eu-enabler),
which identified the relevant eligibility values and is licensed under
Apache-2.0.

This repository intentionally avoids persistent loop and LaunchDaemon
approaches. See [NOTICE](NOTICE) for attribution and change notes.

## License

Apache License 2.0. See [LICENSE](LICENSE).
