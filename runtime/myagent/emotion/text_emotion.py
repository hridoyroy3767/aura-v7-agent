"""01 — Text emotion: deterministic lexicon scoring over the user's line.

Bangla first (the user's language), English alongside, plus punctuation and
emoji signals. This is a transparent heuristic, not a model: every hit is a
listed marker, scores are inspectable, and with no markers the result is an
honest neutral. Confidence = winner's share of total signal, discounted when
only one weak marker fired — the empathy gate downstream refuses to act on
thin evidence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

EMOTIONS = ("happy", "sad", "angry", "frustrated", "worried",
            "confused", "excited", "calm", "neutral")

# (marker, weight) per emotion. Markers match as substrings of the
# punctuation-normalized, casefolded line; multi-word phrases weigh 2.
_LEXICON: dict[str, tuple[tuple[str, float], ...]] = {
    "happy": (
        ("খুব ভালো লাগছে", 2.0), ("ভালো লাগছে", 2.0), ("খুশি", 1.0),
        ("আনন্দ", 1.0), ("অভিনন্দন", 1.0), ("গর্ব", 1.0), ("দারুণ খবর", 2.0),
        ("result ভালো", 1.0), ("রেজাল্ট ভালো", 2.0), ("পাস করেছি", 2.0),
        ("ভালো হয়েছে", 1.0), ("খুশির খবর", 2.0),
        ("happy", 1.0), ("glad", 1.0), ("great news", 2.0), ("delighted", 1.5),
        ("congratulations", 1.5), ("i passed", 2.0), ("proud of", 1.5),
    ),
    "excited": (
        ("ওয়াও", 1.5), ("wow", 1.5), ("অসাধারণ", 1.5), ("amazing", 1.5),
        ("awesome", 1.5), ("incredible", 1.5), ("brilliant", 1.5),
        ("excited", 1.5), ("can't wait", 2.0), ("অপেক্ষা করতে পারছি না", 2.0),
        ("superb", 1.5),
    ),
    "sad": (
        ("মন খারাপ", 2.0), ("মনটা খারাপ", 2.0), ("মনটা ভালো নেই", 2.0), ("মন ভালো নেই", 2.0),
        ("খারাপ লাগছে", 1.5),
        ("খুব খারাপ লাগছে", 2.0), ("দুঃখ", 1.0), ("কষ্ট হচ্ছে", 1.5),
        ("কাঁদতে", 1.0), ("একা লাগছে", 1.5), ("অসহায়", 1.5),
        ("মিস করছি", 1.0), ("ভালো নেই", 1.5),
        ("sad", 1.0), ("feeling down", 2.0), ("lonely", 1.5),
        ("depressed", 1.5), ("hopeless", 1.5), ("miss you", 1.0),
        ("i am sad", 2.0), ("i'm sad", 2.0),
    ),
    "angry": (
        ("রাগ হচ্ছে", 2.0), ("রেগে গেছি", 2.0), ("খুব রাগ", 2.0),
        ("মেজাজ খারাপ", 1.5), ("অসহ্য রাগ", 2.0),
        ("angry", 1.5), ("furious", 2.0), ("outrageous", 1.5),
        ("i am angry", 2.0),
    ),
    "frustrated": (
        ("boring", 1.5), ("বোরিং", 1.5), ("বিরক্তিকর", 1.0),
        ("কতবার বললাম", 2.0), ("কাজ করছে না", 2.0), ("কাজ হচ্ছে না", 2.0),
        ("আবার সেই", 1.5), ("বারবার একই", 2.0), ("বিরক্ত হয়ে গেছি", 2.0),
        ("বিরক্ত", 1.0), ("উফফ", 1.0), ("uff", 1.0), ("ধুর", 1.0),
        ("same problem", 2.0), ("frustrated", 1.5), ("annoying", 1.5),
        ("fed up", 2.0),
    ),
    "worried": (
        ("দুশ্চিন্তা", 2.0), ("চিন্তায় আছি", 2.0), ("ভয় লাগছে", 1.5),
        ("টেনশন", 1.5), ("চিন্তা হচ্ছে", 1.5), ("কী হবে", 1.0),
        ("worried", 1.5), ("anxious", 1.5), ("what if", 1.0),
        ("i am worried", 2.0),
    ),
    "confused": (
        ("বুঝতে পারছি না", 2.0), ("বুঝতে পারতেছি না", 2.0),
        ("কোনটা করব", 1.5), ("বুঝলাম না", 1.5), ("দ্বিধায়", 1.5),
        ("কী করব বুঝতে", 1.5),
        ("confused", 1.5), ("confusing", 1.5), ("don't understand", 1.5),
        ("do not understand", 1.5), ("i don't get it", 2.0),
    ),
    "calm": (
        ("শান্ত লাগছে", 2.0), ("ভালো আছি", 1.5), ("ঠিক আছি", 1.5),
        ("শান্তি লাগছে", 1.5), ("relaxed", 1.5), ("calm", 1.0),
        ("peaceful", 1.5), ("feeling calm", 2.0),
        # v13.25.12 audit: "আমি শান্ত আছি" / "স্বস্তি লাগছে" missed every
        # marker above and fell through to neutral.
        ("শান্ত আছি", 2.0), ("শান্ত", 1.0), ("স্বস্তি লাগছে", 1.5),
    ),
}

_EMOJI: dict[str, tuple[str, ...]] = {
    "happy": ("😀", "😄", "😂", "🤣", "🙂"),
    "excited": ("🎉", "🤩", "🥳", "😍"),
    "sad": ("😢", "😭", "🥺", "😞"),
    "angry": ("😠", "😡", "🤬"),
    "frustrated": ("😤", "🙄"),
    "worried": ("😟", "😰", "😨"),
    "confused": ("🤔", "😕"),
    "calm": ("😌", "🧘"),
}

_PUNCT = re.compile(r"[।,!?;:\"'()\[\]{}<>«»/\\|@#\$%^&*_+=~`\-–—]")


@dataclass
class TextEmotion:
    scores: dict[str, float]
    primary: str
    confidence: float
    signals: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"scores": dict(self.scores), "primary": self.primary,
                "confidence": self.confidence, "signals": list(self.signals)}


def confidence_from_scores(scores: dict[str, float]) -> tuple[str, float]:
    """Winner + confidence share, discounted when evidence is thin."""
    positive = {k: v for k, v in scores.items() if v > 0}
    if not positive:
        return "neutral", 0.5
    total = sum(positive.values())
    primary = max(positive, key=lambda k: positive[k])
    share = positive[primary] / total if total > 0 else 0.0
    confidence = share * min(1.0, 0.55 + 0.15 * total)
    # Margin term: when a runner-up is nearly tied ("ভালো আছি, কিন্তু
    # চিন্তায় আছি"), the evidence is genuinely split — confidence must fall
    # below the empathy gate instead of steering on a coin flip. A single
    # dominant reading (runner-up 0) keeps the full confidence.
    ordered = sorted(positive.values(), reverse=True)
    runner_up = ordered[1] if len(ordered) > 1 else 0.0
    top = ordered[0]
    margin = 1.0 - (runner_up / top) if top > 0 else 0.0
    confidence *= 0.6 + 0.4 * margin
    return primary, round(min(confidence, 1.0), 3)


def analyze_text(text: str) -> TextEmotion:
    raw = text or ""
    scores: dict[str, float] = {e: 0.0 for e in EMOTIONS}
    signals: list[str] = []
    normalized = " " + _PUNCT.sub(" ", raw.casefold()) + " "
    normalized = re.sub(r"\s+", " ", normalized)

    def bump(emotion: str, marker: str, weight: float) -> None:
        hits = normalized.count(" " + marker + " ") if " " not in marker \
            else normalized.count(marker)
        if hits:
            scores[emotion] += weight * min(hits, 2)
            signals.append(marker)

    for emotion, markers in _LEXICON.items():
        for marker, weight in markers:
            bump(emotion, marker, weight)

    # v13.25.3 — negation. A marker that is immediately negated must not
    # score for its emotion: Bangla negates AFTER the verb phrase
    # ("ভালো লাগছে না" ≠ happy), English BEFORE the adjective
    # ("not happy"). Without this, "কিছুই ভালো লাগছে না" alone scored
    # happy 2.0 and outranked the sadness around it. Subtraction is per
    # negated occurrence (capped like the bump, floored at zero) and is
    # recorded in signals — never a flip into the opposite emotion.
    _NEG_PHONE_AFTER = (" না ", " নেই ", " নয় ", " not ")
    _NEG_PHONE_BEFORE = ("not ", "no ", "never ")
    for emotion, markers in _LEXICON.items():
        for marker, weight in markers:
            neg = 0
            for suf in _NEG_PHONE_AFTER:
                neg += normalized.count(" " + marker + suf)
            for pre in _NEG_PHONE_BEFORE:
                neg += normalized.count(" " + pre + marker + " ")
            if neg:
                cut = weight * min(neg, 2)
                scores[emotion] = max(0.0, scores[emotion] - cut)
                signals.append(f"neg:{marker}")

    for emoji, (emotion,) in ((e, (emo,)) for emo, es in _EMOJI.items() for e in es):
        hits = raw.count(emoji)
        if hits:
            scores[emotion] += 1.0 * min(hits, 2)
            signals.append(emoji)

    bangs = raw.count("!")
    if bangs >= 3:
        scores["excited"] += 1.0
        scores["angry"] += 0.5
        signals.append("!!!")
    elif bangs == 2:
        scores["excited"] += 0.5
        signals.append("!!")
    if "..." in raw or "…" in raw:
        scores["sad"] += 0.5
        scores["confused"] += 0.5
        signals.append("...")

    # Shouting (English ALL-CAPS words) nudges angry/frustrated — never alone enough.
    caps = [w for w in re.findall(r"[A-Z]{3,}", raw)]
    if len(caps) >= 2:
        scores["angry"] += 0.5
        scores["frustrated"] += 0.5
        signals.append("CAPS")

    primary, confidence = confidence_from_scores(scores)
    return TextEmotion(scores=scores, primary=primary,
                       confidence=confidence, signals=signals)
