# Safe iPhone Mirroring Launcher Approach

## Design Goals

- Keep the eligibility change short-lived
- Preserve and verify the original file
- Avoid boot persistence and background loops
- Make recovery explicit
- Keep all behavior local and inspectable

## Current Flow

1. Run `sudo python3 eligibility_tool.py launch`, or start a locally compiled
   launcher built from `terminal_launcher.applescript.template`.
2. The launcher checks whether iPhone Mirroring is already running.
3. If it is running, the launcher brings Apple's app forward.
4. If it is closed, the launcher opens Terminal and runs the local Python tool
   through `sudo`.
5. Enter the Mac administrator password.
6. The tool reads Apple's eligibility database.
7. It validates that the expected structure and three keys exist.
8. It creates a timestamped backup containing:
   - The exact original bytes
   - A SHA-256 checksum
   - Ownership, permissions, flags, and extended attributes
9. It changes only these eligibility values:
   - Eligibility answer: `2 -> 4`
   - Billing country state: `2 -> 3`
   - Location country state: `2 -> 3`
10. It temporarily marks the database immutable so `eligibilityd` cannot
    immediately undo the change.
11. It launches Apple's real `/System/Applications/iPhone Mirroring.app`.
12. After three seconds, it removes the lock and restores the exact original
    database bytes and metadata.
13. iPhone Mirroring may remain operational because Apple checked eligibility
    during startup.

The core restoration is protected by a `finally` block, so ordinary errors still
trigger restoration.

## Why This Differs From Persistent Workarounds

The upstream project identified the eligibility values involved in the regional
iPhone Mirroring check. This implementation uses that discovery but focuses on a
short-lived, backed-up, validated, and automatically restored launch flow.

Unlike persistent loop or LaunchDaemon approaches, this tool does not install a
background service, does not start at boot, and does not keep rewriting the
eligibility database.

This project is informed by upstream work; it is not presented as a GitHub fork.

There was no obviously malicious behavior in the reviewed upstream code. The
concern is safety engineering and persistence, not evidence that it was malware.

## Safety Properties

- The modification exists for only about three seconds in the normal launch
  flow.
- Restoration is exact and automatic.
- Backups include checksums and original metadata.
- Atomic file replacement reduces corruption risk.
- The expected structure is validated before writing.
- Concurrent runs are prevented with a lock.
- A password is required for every cold launch.
- Upstream GitHub changes cannot automatically reach this Mac.
- Everything executed is local and readable.
- SIP remains enabled.

## Remaining Risks

- Terminal retains Full Disk Access while testing, which is a broad permission.
- The Python tool runs as root during launch.
- The launcher executes `eligibility_tool.py`, so malicious modification of that
  local file would be dangerous.
- A power loss, forced reboot, or `SIGKILL` during the three-second window could
  prevent automatic restoration.
- The immutable flag briefly blocks all legitimate writers to the database, not
  only the three edited keys.
- Backups accumulate over time.
- The approach depends on undocumented macOS internals and could break after an
  update.
- Apple could change when eligibility is checked.
- This may conflict with Apple's intended regional availability checks and is
  unsupported by Apple.

## Repository Position

This is a standalone local Git repository intended to be published under the
user's control as `iphone-mirroring-safe-launcher`.

The repository should stay small and inspectable. The Python CLI is the primary
path. The AppleScript launcher is a readable optional template, and generated
`.app` bundles are intentionally ignored because they are machine-specific.
