"""Non-destructive Write-If-Missing Markdown and JSON mirror store for Gemini chats."""

from mxy.qs.takeout.gemini import store  # ChatMirrorStore


class GeminiChatMirrorStore(store.ChatMirrorStore):
    """Backward-compatible subclass shim for gemini.store.ChatMirrorStore."""
