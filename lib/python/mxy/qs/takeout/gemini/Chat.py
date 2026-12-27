"""Chronologically stitched Gemini Chat model and conversation-level telemetry."""

from mxy.qs.takeout.gemini import model  # Chat


Chat = model.Chat

def _bind_chat_aliases() -> None:
    """No-op compatibility hook retained for Chat re-export shim."""
    return None


_bind_chat_aliases()
