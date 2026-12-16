"""The single *active device* shared by every page.

USB polling can report several devices at once. Rather than let each page keep its own
selector and drift out of step, one :class:`ActiveDeviceModel` holds the list of confirmed
identities and which one is active. The top bar shows the picker; pages follow the model.

A device is addressed by a stable ``serial|source|state`` key so the selection survives a
refresh that returns the same devices, and changes when a device's state does (for example a
phone moving from ``unauthorized`` to ``device``).
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.core.android_service import AndroidIdentity


class ActiveDeviceModel(QObject):
    """List of connected identities plus the active one, with change notifications.

    Signals:
        identities_changed: the set of connected devices changed (rebuild the picker).
        current_changed: the active device changed (``AndroidIdentity`` or ``None``).
    """

    identities_changed = Signal(tuple)
    current_changed = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._identities: tuple[AndroidIdentity, ...] = ()
        self._key: str | None = None

    @staticmethod
    def key_of(identity: AndroidIdentity) -> str:
        """Stable key identifying one device in one state."""
        return f"{identity.serial}|{identity.source}|{identity.state}"

    @property
    def identities(self) -> tuple[AndroidIdentity, ...]:
        """All currently connected confirmed identities."""
        return self._identities

    @property
    def current_key(self) -> str | None:
        """Key of the active device, or ``None`` when nothing is connected."""
        return self._key

    @property
    def current(self) -> AndroidIdentity | None:
        """The active identity, or ``None``."""
        return next((i for i in self._identities if self.key_of(i) == self._key), None)

    def set_identities(self, identities: tuple[AndroidIdentity, ...]) -> None:
        """Replace the device list, keeping the active device if it is still present.

        When the previous selection is gone (or there was none), the first device becomes
        active. Emits ``identities_changed`` always and ``current_changed`` when the active
        device actually changed.
        """
        self._identities = tuple(identities)
        keys = [self.key_of(i) for i in self._identities]
        previous = self._key
        if self._key not in keys:
            self._key = keys[0] if keys else None
        self.identities_changed.emit(self._identities)
        if self._key != previous:
            self.current_changed.emit(self.current)

    def set_current_key(self, key: str | None) -> None:
        """Make the device with ``key`` active (ignored if it is not connected)."""
        if key == self._key:
            return
        if key is not None and key not in [self.key_of(i) for i in self._identities]:
            return
        self._key = key
        self.current_changed.emit(self.current)
