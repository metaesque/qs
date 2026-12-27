"""Atomic mtime and size-keyed header cache for fast GeminiChatCatalog listing and stats."""

from mxy.qs.takeout.gemini import catalog  # HeaderCache


class ChatCatalogHeaderCache(catalog.HeaderCache):
    """Backward-compatible subclass shim for gemini.catalog.HeaderCache."""
