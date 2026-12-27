"""Wave naming, Section-6 schema validation, and induced-KB preflight."""

from mxy.qs.takeout.gemini import corpus  # WavePreflight


class CorpusWavePreflight(corpus.WavePreflight):
    """Backward-compatible subclass shim for gemini.corpus.WavePreflight."""
