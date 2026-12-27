"""Builder for 2-turn meta-chat queues, audiox batch manifests, and family digests."""

from mxy.qs.takeout.gemini import corpus  # ManifestBuilder


class CorpusBatchManifestBuilder(corpus.ManifestBuilder):
    """Backward-compatible subclass shim for gemini.corpus.ManifestBuilder."""
