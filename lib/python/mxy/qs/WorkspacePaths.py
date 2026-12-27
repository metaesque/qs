"""Backward-compatible WorkspacePaths alias shim for mxy.qs.Paths."""

from mxy import qs

WorkspacePaths = qs.Paths

__all__ = ["WorkspacePaths"]
