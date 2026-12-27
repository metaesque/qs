"""Packs QS chat and AudioX queues into autonomous GemX SPRINT waves."""

from mxy.qs.takeout.gemini import corpus  # SprintPacker


class CorpusSprintPacker(corpus.SprintPacker):
    """Backward-compatible subclass shim for gemini.corpus.SprintPacker."""
