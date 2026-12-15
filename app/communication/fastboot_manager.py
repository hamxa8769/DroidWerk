"""Fastboot communication. **Planned: Phase 2. Not implemented.**

Phase 2 will wrap Google's official ``fastboot`` binary from Android SDK Platform-Tools for
read-only queries (``fastboot devices``, ``fastboot getvar``). Write operations such as
flashing are out of scope until the Phase 4 safety workflow (confirmation, verification and
dry-run) exists.
"""
