"""Tests for the shared active-device model."""

from __future__ import annotations

import pytest

from app.core.android_service import AndroidIdentity
from app.ui.active_device import ActiveDeviceModel

pytestmark = pytest.mark.ui


def _ident(serial: str, state: str = "device", model: str | None = None) -> AndroidIdentity:
    return AndroidIdentity(serial=serial, source="adb", state=state, model=model)


def test_first_device_becomes_active(qapp) -> None:  # type: ignore[no-untyped-def]
    model = ActiveDeviceModel()
    events: list[object] = []
    model.current_changed.connect(events.append)
    a, b = _ident("A"), _ident("B")
    model.set_identities((a, b))
    assert model.current is a
    assert events == [a]


def test_selection_survives_refresh_with_same_devices(qapp) -> None:  # type: ignore[no-untyped-def]
    model = ActiveDeviceModel()
    a, b = _ident("A"), _ident("B")
    model.set_identities((a, b))
    model.set_current_key(ActiveDeviceModel.key_of(b))
    assert model.current is b
    changes: list[object] = []
    model.current_changed.connect(changes.append)
    # A fresh poll returns new identity objects with the same keys.
    model.set_identities((_ident("A"), _ident("B")))
    assert model.current_key == ActiveDeviceModel.key_of(b)
    assert changes == []  # current device did not change, so no signal


def test_active_falls_back_when_device_unplugged(qapp) -> None:  # type: ignore[no-untyped-def]
    model = ActiveDeviceModel()
    a, b = _ident("A"), _ident("B")
    model.set_identities((a, b))
    model.set_current_key(ActiveDeviceModel.key_of(b))
    model.set_identities((a,))  # b removed
    assert model.current is a
    model.set_identities(())
    assert model.current is None
    assert model.current_key is None


def test_state_change_is_a_new_key(qapp) -> None:  # type: ignore[no-untyped-def]
    model = ActiveDeviceModel()
    model.set_identities((_ident("A", state="unauthorized"),))
    first_key = model.current_key
    changes: list[object] = []
    model.current_changed.connect(changes.append)
    model.set_identities((_ident("A", state="device", model="Pixel"),))
    assert model.current_key != first_key
    assert len(changes) == 1
    assert model.current is not None and model.current.model == "Pixel"


def test_set_unknown_key_is_ignored(qapp) -> None:  # type: ignore[no-untyped-def]
    model = ActiveDeviceModel()
    model.set_identities((_ident("A"),))
    model.set_current_key("does|not|exist")
    assert model.current_key == ActiveDeviceModel.key_of(_ident("A"))
