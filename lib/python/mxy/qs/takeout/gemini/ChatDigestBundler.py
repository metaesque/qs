"""Meta-analysis & compaction-safe Markdown digest bundler for Gemini chats."""

from mxy.qs.takeout.gemini import digest  # DigestBundler


class ChatDigestBundler(digest.DigestBundler):
    """Backward-compatible subclass shim for gemini.digest.DigestBundler."""
