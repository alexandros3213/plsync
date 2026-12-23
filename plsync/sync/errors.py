"""Errors shared by the sync manager and its mixins."""

from __future__ import annotations


class ManualError(ValueError):
    """A manual action (upload, link, accept...) can't be done; the message is for the user."""


class NotFoundError(ManualError):
    """plsync has no such playlist or song (the web API answers 404)."""


class SyncBusy(RuntimeError):
    pass
