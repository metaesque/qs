"""Backward-compatible Prompt re-export shim for mxy.qs.takeout.gemini."""

from mxy.core import workspace  # GeminiTokenCounter
from mxy.qs.takeout.gemini import model  # Prompt

GeminiTokenCounter = workspace.GeminiTokenCounter
Prompt = model.Prompt
