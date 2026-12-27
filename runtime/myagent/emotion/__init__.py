"""AURA Emotion & Empathy System (v13.25).

Emotion detection is NOT the Soul: the Soul decides how AURA speaks; this
system reads momentary emotional SIGNALS in the user's own words (and, for
voice, coarse energy features) and hands the planner a tone hint so the
reply fits the person — comfort for a sad line, calm steps for a frustrated
one, a short celebration for good news.

Honesty rules baked into every module here:
- a detected emotion is a SIGNAL, never a certainty — low confidence means
  no hint at all, never a guessed label announced to the user;
- nothing about detected emotions is persisted (in-memory state only,
  diagnostics are log lines, there is no emotion history table);
- the toggle lives in Settings → Emotion and gates everything here.
"""
from .emotion_engine import EmotionEngine
from .text_emotion import TextEmotion, analyze_text

__all__ = ["EmotionEngine", "TextEmotion", "analyze_text"]
