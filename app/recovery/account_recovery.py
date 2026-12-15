"""Legitimate account, screen-lock and ownership recovery guidance.

DroidWerk does **not** bypass Factory Reset Protection, remove Google or manufacturer accounts,
defeat screen locks or extract credentials. This module explains the official routes instead.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GuidanceTopic:
    """One situation and the official steps for it."""

    key: str
    title: str
    summary: str
    steps: tuple[str, ...]


TOPICS: tuple[GuidanceTopic, ...] = (
    GuidanceTopic(
        "frp",
        "Device asks for the previous Google account after a reset",
        "This is Factory Reset Protection (FRP). It is an anti-theft feature, and only the account "
        "owner can clear it.",
        (
            "Sign in with the Google account that was last synced on the device.",
            "Forgot the password? Use Google Account Recovery: https://accounts.google.com/signin/recovery",
            "Bought the device second-hand? Ask the seller to remove it from their Google account "
            "(myaccount.google.com → Security → Your devices) or to sign in once.",
            "Still locked? Contact the manufacturer or an authorised service centre with proof of "
            "purchase. They can verify ownership.",
            "Wait for the password-change lockout to end if you recently changed the password: "
            "Google may block sign-in on reset devices for a period after a change.",
        ),
    ),
    GuidanceTopic(
        "screen_lock",
        "Forgot the screen lock (PIN, pattern or password)",
        "Android encrypts user data with the lock, so a forgotten lock cannot be removed without "
        "erasing data.",
        (
            "Try any backup unlock options the device offers (some manufacturers provide account-"
            "based unlock services; check their official support site).",
            "Otherwise, factory reset from recovery mode (see the recovery guide). ALL DATA ON THE "
            "DEVICE IS ERASED.",
            "After the reset, sign in with the device's Google account (FRP).",
            "Restore your data from your Google / manufacturer cloud backup.",
        ),
    ),
    GuidanceTopic(
        "manufacturer_account",
        "Manufacturer account lock (Samsung, Xiaomi …)",
        "Some manufacturers add their own anti-theft account lock.",
        (
            "Sign in with that manufacturer account, or use the manufacturer's official account "
            "recovery on its website.",
            "If the account cannot be recovered, visit an authorised service centre with proof of "
            "purchase and identification.",
        ),
    ),
    GuidanceTopic(
        "lost_device",
        "Lost or stolen device",
        "Use the official remote tools. Do not try to unlock a device that is not yours.",
        (
            "Locate, lock or erase it with Google Find My Device: https://www.google.com/android/find",
            "Report it to your carrier and the police. Keep the IMEI from the box or invoice.",
        ),
    ),
    GuidanceTopic(
        "setup_activation",
        "Setup or activation problems",
        "Most activation issues are network, date/time or account related.",
        (
            "Connect to a reliable Wi-Fi network and check the date and time.",
            "Remove and reinsert the SIM card, then restart the setup wizard.",
            "Make sure the Google account has no pending security checks (sign in on a browser "
            "first).",
        ),
    ),
)

NOT_SUPPORTED = (
    "DroidWerk does not remove FRP, Google or manufacturer accounts, screen locks or carrier "
    "locks, and does not read or change IMEI. These protections stop stolen phones from being "
    "reused. Removing them without the owner's credentials is not supported. Use the official "
    "routes above."
)


def topic(key: str) -> GuidanceTopic:
    """Look up a topic by key."""
    for item in TOPICS:
        if item.key == key:
            return item
    raise KeyError(key)
