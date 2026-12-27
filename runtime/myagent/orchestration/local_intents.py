"""P2 — local-first intents: commands that must work without a cloud planner.

Why this exists (v7.1.3): the text planner calls a remote model, and on a network where
the provider endpoint is unreachable every one of those calls ends in `E_TIMEOUT` — even
though opening YouTube needs no intelligence at all. v7.2 widens the net after the user
showed that real speech ("open YouTube", "turn the volume down", "play a song by name")
slipped through the old strict matcher and fell back to the unreachable model.

Safety rules, all deliberate:
* a negation token anywhere ("no", "not", and the Bengali-script negation) disarms every
  local path — the model handles those, because "do NOT open YouTube" must never open YouTube;
* the exact-target family (open/settings/status) still requires the whole utterance to
  reduce to one target after dressing words are stripped — a false negative is fine,
  a false positive is not;
* the pattern families (volume, song, tabs) require their own explicit keyword
  (volume/sound, song/YouTube, tab — English or Bengali script) plus an action word — nothing else matches;
* the verbs produced are R0/R1 plus the R2 screen verbs (v13.0+), and the steps
  still travel through `Planner.plan`'s normal loop, so the policy engine judges
  every step exactly as it judges a model's plan — a faster path to the same
  gate, never a bypass (every verb runs on the user's instruction; no approval
  card exists on any path).
"""
from __future__ import annotations

import re
from urllib.parse import quote_plus

from ..providers.router import Plan, PlanStep

#: Words that only dress up an imperative; stripped from both ends before exact matching.
_DRESS = {
    # Bengali pronouns / politeness / imperative endings
    "খোলো", "খুলো", "খোলা", "খুলে", "ওপেন", "করো", "কর", "করেন", "করে", "করবে", "করবেন",
    "চালু", "দাও", "দে", "দিয়ে", "দেখাও", "দেখান", "বলো", "বল", "যাও", "তো", "নাও", "নিয়ে",
    "প্লিজ", "দয়া", "তুমি", "আপনি", "আমাকে", "তোমাকে", "আমি", "আমরা", "জরা", "একটু",
    # English imperatives / politeness
    "please", "open", "launch", "start", "show", "the", "for", "me", "go", "to",
    "can", "you", "could", "would", "my", "need", "want",
}

#: Anywhere in the utterance → no local action at all ("do NOT open YouTube" must never open YouTube).
# v9.9 — romanized negation is real: "brightness komao na" must never dim the
# screen ("na" is the spoken negation). Same safety tradeoff as the Bengali-script tokens themselves.
_NEGATIONS = {"না", "নয়", "নেই", "don't", "dont", "do not", "not", "never",
              "na", "nei", "noy"}

#: A bare link only counts when nothing but dressing words surrounds it.
_URL_RE = re.compile(r"https?://[^\s<>\"'।]+", re.I)

#: Exact targets after dressing-stripped normalisation → (verb, args).
_TARGETS: dict[str, tuple[str, dict]] = {
    # YouTube — the headline request; the browser opens, no model involved.
    "ইউটিউব": ("open_url", {"url": "https://www.youtube.com"}),
    "ইউটিউবটা": ("open_url", {"url": "https://www.youtube.com"}),
    "ইউটিউবটি": ("open_url", {"url": "https://www.youtube.com"}),
    "ইউটিউবে": ("open_url", {"url": "https://www.youtube.com"}),
    "youtube": ("open_url", {"url": "https://www.youtube.com"}),
    "youtube.com": ("open_url", {"url": "https://youtube.com"}),
    "www.youtube.com": ("open_url", {"url": "https://www.youtube.com"}),
    "m.youtube.com": ("open_url", {"url": "https://m.youtube.com"}),
    # Windows Settings (home page — a named section still belongs to the model)
    "সেটিং": ("open_windows_settings", {}),
    "সেটিংস": ("open_windows_settings", {}),
    "সেটিংসে": ("open_windows_settings", {}),
    "সেটিংএ": ("open_windows_settings", {}),
    "settings": ("open_windows_settings", {}),
    "setting": ("open_windows_settings", {}),
    "windows settings": ("open_windows_settings", {}),
    # System status — a pure local read.
    "অবস্থা": ("get_system_status", {}),
    "স্ট্যাটাস": ("get_system_status", {}),
    "সিস্টেম স্ট্যাটাস": ("get_system_status", {}),
    "সিস্টেমের অবস্থা": ("get_system_status", {}),
    "status": ("get_system_status", {}),
    "system status": ("get_system_status", {}),
}

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_NUM_RE = re.compile(r"^[০-৯]{1,3}$|^\d{1,3}$")

_VOL_WORDS = ("ভলিউম", "সাউন্ড", "আওয়াজ", "শব্দ", "volume", "sound",
              "awaz", "awaaj", "awaj")
# v9.9 — romanized transliteration is how real users type ("britness kamao", "volume komao").
# Before this, the Bengali-script "volume down" matched but "volume kamao" did not — the word list was
# matching only the native script, so the request fell through to a slow/absent cloud model.
_DOWN_HINTS = ("ডাউন", "down", "কমাও", "কামাও", "কমান", "কমায়ে", "কমানো",
               "kamao", "komao", "koma", "komaw", "kamaw")
_UP_HINTS = ("আপ", "up", "বাড়াও", "বাড়ান", "বাড়ানো", "বাড়িয়ে",
             "barao", "burao", "barhao", "barhan")
# v9.9 — brightness (screen light): "britness kamao" was the field screenshot's
# exact words — no family matched them, so the turn waited on the cloud model and
# died in E_TIMEOUT. All spellings below come from how users actually type it.
_BRIGHT_WORDS = ("ব্রাইটনেস", "ব্রাইটনেছ", "উজ্জ্বলতা", "আলো")
_BRIGHT_EN = {"brightness", "britness", "brightnes", "britnesss", "bright"}
_YT_HINTS = ("ইউটিউব", "youtube")
_SONG_HINTS = ("গান", "সং", "song", "songs")
_SONG_ACTIONS = ("চালাও", "চালাবে", "চালিয়ে", "চাল", "প্লে", "শোনাও", "শোনাবে", "play")
_TAB_HINTS = ("ট্যাব", "ট্যাবগুলো", "tab", "tabs")
_TAB_ACTIONS = ("দেখাও", "দেখা", "কত", "কয়টা", "কয়েকটি", "লিস্ট", "আছে", "বলো", "বল",
                "list", "show", "say")
_FILLER = {"টা", "টি", "গুলো", "একটা", "একটি", "খোঁজ", "খুঁজে", "করে", "এর", "ওয়ালা", "ওয়ালি",
           "find", "the", "this", "that", "on", "in", "a", "an", "my", "is"}
# v7.3 families — weather, capture, radios, google (ADR-029)
_WEATHER_TRIGGERS = {"কি", "কেমন", "আছে", "বলো", "দেখাও", "দাও", "খবর", "tell", "how", "what", "is"}
_WEATHER_BLOCK = {"লেখো", "লিখে", "রিপোর্ট", "রিপোর্টটা", "report"}
_WEATHER_NOISE = {"আজকের", "আজ", "কালকে", "কি", "কেমন", "আছে", "বলো", "দেখাও", "টা", "টি", "আর"}
_SHOT_ACTIONS = ("নাও", "তোলো", "তোল", "নিতে", "take", "click")
# v13.11 — the plain view verbs for "স্ক্রিন দেখো" (see _explain_intent).
_VIEW_WORDS = {"দেখো", "দেখাও", "দেখ", "দেখে", "দেখেন", "দেখিয়ে",
               "look", "see", "show"}
_SETTINGS_WORDS = ("সেটিং", "সেটিংস", "সেটিংসে", "settings", "setting")
_RADIO_ON = ("চালু", "on", "কানেক্ট", "কানেকশন", "connect")
_RADIO_OFF = ("বন্ধ", "off", "disconnect")
_GOOGLE_SEARCH = ("সার্চ", "search", "খোঁজ", "খুঁজে", "find")
# v7.4 — "what is on the screen" → look at the screen and describe it (runs on the user's instruction)
# v13.5 field fix (user report 2026-12-24: "screen read korte pare na"): the plain
# phrasings people actually type — "স্ক্রিনটা পড়ো", "screen read koro", "স্ক্রিন
# দেখাও" — now route deterministically. Every one of these still requires a screen
# word in the utterance (the has_screen check below), so none can fire on anything
# else; the spoken-negation disarm still applies before any of this runs.
_EXPLAIN_HINTS = ("ব্যাখ্যা", "ব্যাখ্যাটা", "explain", "describe",
                  "কি আছে", "কী আছে", "কি দেখা", "কী দেখা",
                  "বলো কি", "বলো কী", "দেখে বলো", "বলো কেমন",
                  # v13.5: the plain read-phrasings. "দেখাও"/"দেখো" are deliberately
                  # NOT here — "স্ক্রিনশট দেখাও" ("show me the screenshot") is a
                  # pinned decision that stays with the model (test_local_intents).
                  "পড়ো", "পড়", "পড়ে", "পড়ব", "পড়তে", "পড়া",
                  "read", "poro")


def _tokens(text: str) -> list[str]:
    lowered = text.strip().lower()
    # sentence punctuation never carries meaning here; Bengali danda included
    lowered = re.sub(r"[!?।,.;:…\"'`(){}\[\]]+", " ", lowered)
    return lowered.split()


def _reduce(tokens: list[str]) -> str:
    """Strip dressing words from both ends until only the core utterance remains."""
    while tokens and tokens[0] in _DRESS:
        tokens = tokens[1:]
    while tokens and tokens[-1] in _DRESS:
        tokens = tokens[:-1]
    return " ".join(tokens)


def _plan(verb: str, args: dict, why: str) -> Plan:
    return Plan(steps=[PlanStep(verb=verb, args=dict(args), why=why)], source="local")


def _number(tokens: list[str]) -> int | None:
    for t in tokens:
        if _NUM_RE.match(t):
            n = int(t.translate(_BN_DIGITS))
            if 0 <= n <= 100:
                return n
    return None


# ── v7.9: chit-chat and diagnostics answer locally (no provider round-trip) ──
_GREET_ROOTS = {"hi", "hello", "hey", "হাই", "হ্যালো", "হ্যাই", "আসসালামু",
                "সালাম", "assalamu"}
_CHATTER_OK = _GREET_ROOTS | {"কেমন", "আছো", "আছেন", "আছ", "how", "are", "you",
                              "ভালো", "আছি", "ধন্যবাদ", "thanks", "thank", "আমি",
                              "ঠিক", "বলো", "করতে", "হবে",
                              # romanized chit-chat ("ki koro", "kemon acho",
                              # "valo achi", "dhonnobad") — conversation only, never an
                              # action, so widening this set cannot open anything.
                              "ki", "kemon", "kemon", "acho", "achho", "achis",
                              "valo", "bhalo", "valoi", "achi", "thik", "dhonnobad",
                              "koro", "korchi", "korcho", "bolo", "ar", "kono",
                              "dorkar", "hobe", "khobor", "ki", "obossoi", "ami",
                              "tumi", "apni", "tomake", "amake"}
# v13.9: the product's OWN error hints tell the user to say "run diagnostics"
# (ipc.ts E_TOOL_FAILED / E_NO_BACKEND) — but "diagnostics" (plural) was not in
# the roots, so the exact phrase we teach people to say fell through to the
# model… which is unavailable in exactly the situations that show those hints.
# The plural, "diagnosis" and the little words in "run a/the diagnostic(s)" are
# now part of the offline phrase set.
_DIAG_ROOTS = {"ডায়াগনস্টিক", "ডাগনস্টিক", "ডায়াগনোস্টিক", "diagnostic",
               "diagnostics", "diagnosis",
               "diagnose", "doctor", "ডাক্তার", "সেলফটেস্ট", "selftest", "self-test"}
_DIAG_OK = _DIAG_ROOTS | {"চালাও", "করো", "run", "check", "দেখাও", "কর", "a", "the", "সিস্টেম"}


def _say(text: str) -> Plan:
    return Plan(steps=[], question=text, source="local")


_OPEN_VERBS = {"খোলো", "খুলে", "খুল", "ওপেন", "open", "চালাও", "চাল",
               "লঞ্চ", "launch", "দেখাও", "show", "ইউজ", "use", "ব্যবহার"}
#: "open Chrome in <name> profile" — the words before this marker name the browser profile
_PROFILE_MARKERS = {"প্রোফাইলে", "প্রোফাইল", "প্রোফাইলের", "profile", "profiles"}
# v8.1: every alias maps to an exe_id the executor's ALLOW list ACTUALLY knows
# (calc, winword, powerpnt …). "calculator"/"word"/"powerpoint" were not keys there,
# so "open the calculator"/"open Word" planned an app the launcher then refused —
# one half of the "PC control is not working" report.
_APP_ALIASES = {
    "notepad": "notepad", "নোটপ্যাড": "notepad",
    "chrome": "chrome", "ক্রোম": "chrome", "গুগলক্রোম": "chrome",
    "edge": "edge", "এজ": "edge",
    "word": "winword", "ওয়ার্ড": "winword", "ms word": "winword",
    "excel": "excel", "এক্সেল": "excel",
    "powerpoint": "powerpnt", "পাওয়ারপয়েন্ট": "powerpnt",
    "calculator": "calc", "ক্যালকুলেটর": "calc", "ক্যালকুলেটার": "calc",
    "explorer": "explorer", "ফাইলএক্সপ্লোরার": "explorer",
    "taskmgr": "taskmgr", "task manager": "taskmgr", "টাস্কম্যানেজার": "taskmgr",
    "mspaint": "mspaint", "paint": "mspaint", "পেইন্ট": "mspaint",
    "terminal": "terminal", "টার্মিনাল": "terminal",
    "camera": "camera", "ক্যামেরা": "camera",
    "copilot": "copilot", "কপিলট": "copilot",
    "spotify": "spotify", "স্পটিফাই": "spotify",
    # v8.2: the words people actually say for "the browser / the file manager"
    "গুগল": "chrome", "ব্রাউজার": "chrome", "browser": "chrome",
    "ফাইল এক্সপ্লোরার": "explorer",
}


def _app_intent(tokens: list[str]) -> Plan | None:
    """ "open Chrome" / "open Chrome in <name> profile" → open_app locally — offline,
    instant, no model round-trip. The profile rides as a plain arg; the launcher
    resolves the name against the browser's own Local State."""
    # v8.2: match two-word aliases too ("open task manager", "open file explorer") —
    # the tokenizer splits on spaces, so a two-word alias never matched as one token.
    keys = list(tokens) + [f"{tokens[i]} {tokens[i + 1]}" for i in range(len(tokens) - 1)]
    names = {_APP_ALIASES[t] for t in keys if t in _APP_ALIASES}
    if len(names) == 1 and set(tokens) & _OPEN_VERBS:
        exe = names.pop()
        args: dict = {"exe_id": exe}
        why = f"local intent: open {exe}"
        for i, t in enumerate(tokens):
            if t in _PROFILE_MARKERS:
                name_words = [w for w in tokens[:i]
                              if w not in _APP_ALIASES and w not in _DRESS
                              and w not in _OPEN_VERBS and w not in _PROFILE_MARKERS]
                if name_words:
                    args["profile"] = " ".join(name_words)
                    why += f" with profile {args['profile']!r}"
                break
        return _plan("open_app", args, why)
    return None


_BROWSER_MARKERS = {"ব্রাউজারে", "ব্রাউজার", "browser", "ডিফল্ট", "default"}
_DOMAIN_IN_TEXT_RE = re.compile(
    r"(?<![\w@/:])((?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::\d+)?(?:/[^\s]*)?)", re.I)


def _browser_open_intent(goal: str, tokens: list[str]) -> Plan | None:
    """ "open youtube.com in the default browser" — a bare domain asked for the browser opens
    in the OS default browser (the reference app's web.open behaviour). The address is read from
    the raw text (tokens split on dots); the scheme is added here so the shared
    http/https validator sees a complete url."""
    if not (set(tokens) & _BROWSER_MARKERS) or not (set(tokens) & _OPEN_VERBS):
        return None
    full = re.search(r"https?://[^\s]+", goal, re.I)
    if full:
        return _plan("open_url", {"url": full.group(0).rstrip(".,!?;:")},
                     "local intent: open this address in the default browser")
    bare = _DOMAIN_IN_TEXT_RE.search(goal)
    if bare:
        return _plan("open_url", {"url": "https://" + bare.group(1)},
                     "local intent: open this address in the default browser")
    return None


def _chatter_intent(goal: str) -> Plan | None:
    tokens = set(_tokens(goal))
    if not tokens or not tokens <= _CHATTER_OK:
        return None                      # any real command word beats chatter
    if tokens & _DIAG_ROOTS:
        return _plan("system_doctor", {}, "self-diagnosis — read-only, no changes")
    if tokens & _GREET_ROOTS:
        return _say("Hi! I am here and ready. What can I do for you?")
    if "কেমন" in tokens or "kemon" in tokens or "how" in tokens:
        return _say("I am doing well, thanks! How are you — what can I help with?")
    if "ধন্যবাদ" in tokens or "dhonnobad" in tokens or "thanks" in tokens or "thank" in tokens:
        return _say("Always here! Tell me if you need anything else.")
    if tokens & {"koro", "korchi", "korcho"}:
        return _say("Nothing in particular — I am ready for you! What can I do?")
    return _say("All good! Tell me what needs doing.")


def _diagnostic_intent(goal: str) -> Plan | None:
    tokens = set(_tokens(goal))
    if tokens and tokens <= _DIAG_OK and tokens & _DIAG_ROOTS:
        return _plan("system_doctor", {}, "self-diagnosis — read-only, no changes")
    return None


def _song_intent(tokens: list[str]) -> Plan | None:
    has_source = any(t.startswith(_YT_HINTS) or t.startswith(_SONG_HINTS) for t in tokens)
    action = next((t for t in tokens if t in _SONG_ACTIONS), None)
    if not has_source or action is None:
        return None
    query_tokens = [t for t in tokens
                    if not t.startswith(_YT_HINTS) and not t.startswith(_SONG_HINTS)
                    and t not in _SONG_ACTIONS and t not in _FILLER]
    if not query_tokens:
        # "play YouTube" with no song named = just open YouTube
        return _plan("open_url", {"url": "https://www.youtube.com"},
                     "local intent: play something on YouTube → open YouTube")
    query = " ".join(query_tokens)
    return _plan("play_youtube", {"query": query},
                 f"local intent: play {query!r} on YouTube")


def _volume_intent(tokens: list[str]) -> Plan | None:
    joined = " ".join(tokens)
    # mute works with or without a volume word ("mute it" / "turn the sound off")
    if "মিউট" in joined or "mute" in joined:
        unmute = "আনমিউট" in joined or "আন মিউট" in joined or "unmute" in joined
        return _plan("set_mute", {"muted": not unmute},
                     "local intent: system mute switch")
    if not any(t in _VOL_WORDS for t in tokens):
        return None
    if "বন্ধ" in joined:
        return _plan("set_mute", {"muted": True}, "local intent: sound off")
    number = _number(tokens)
    down = any(t.startswith("কম") or t in _DOWN_HINTS for t in tokens)
    up = any(t.startswith("বাড়") or t in _UP_HINTS for t in tokens)
    if down or up:
        step = number if number is not None else 20
        delta = step if up else -step
        return _plan("adjust_volume", {"delta": delta},
                     f"local intent: volume {'up' if up else 'down'} by {step}")
    if number is not None:
        return _plan("set_volume", {"level": number},
                     f"local intent: volume to {number}")
    if any(t in {"কত", "কিতনি", "how", "what"} for t in tokens):
        return _plan("get_volume", {}, "local intent: read the volume")
    return None


def _brightness_intent(tokens: list[str]) -> Plan | None:
    """"britness kamao" / "brightness down" / "light up" / "brightness 50" → set_brightness.

    v9.9 — the field screenshot showed exactly this failing: "britness kamao" matched
    no local family (the word list had no brightness, and "kamao" was not a known
    down-action), so the turn went to a slow cloud model and died in E_TIMEOUT.
    Brightness is a local reversible change like the volume: explicit keyword +
    explicit action word, nothing else (the module's safety rule), negation handled
    globally before any family runs.
    """
    if not any(t.startswith(_BRIGHT_WORDS) or t in _BRIGHT_EN for t in tokens):
        return None
    number = _number(tokens)
    down = any(t.startswith("কম") or t in _DOWN_HINTS for t in tokens)
    up = any(t.startswith("বাড়") or t in _UP_HINTS for t in tokens)
    if down or up:
        step = number if number is not None else 20
        delta = step if up else -step
        return _plan("set_brightness", {"delta": delta},
                     f"local intent: brightness {'up' if up else 'down'} by {step}")
    if number is not None:
        return _plan("set_brightness", {"level": number},
                     f"local intent: brightness to {number}")
    return None


def _tabs_intent(tokens: list[str]) -> Plan | None:
    if not any(t.startswith(_TAB_HINTS) or t in _TAB_HINTS for t in tokens):
        return None
    if not any(t in _TAB_ACTIONS for t in tokens):
        return None
    return _plan("list_browser_tabs", {}, "local intent: what tabs are open")


def _weather_intent(tokens: list[str]) -> Plan | None:
    if not any("আবহাওয়া" in t or "ওয়েদার" in t or t == "weather" for t in tokens):
        return None
    if not (_WEATHER_TRIGGERS & set(tokens)):
        return None                       # "dhaka weather" as a *topic* is research → model
    if _WEATHER_BLOCK & set(tokens):
        return None                       # "write a report about the weather" is writing work → model
    place_tokens = [t for t in tokens
                    if not ("আবহাওয়া" in t or "ওয়েদার" in t or t == "weather")
                    and t not in _WEATHER_NOISE and t not in _FILLER]
    place = ""
    if place_tokens:
        place = place_tokens[-1]          # "weather in Satkhira" → the word before the weather word
        if place.endswith("এর") or place.endswith("ের"):
            place = place[:-2]
        elif place.endswith("র"):
            place = place[:-1]
    args = {"location": place} if place else {}
    return _plan("get_weather", args, "local intent: live weather")


_SCAN_WORDS = {"স্ক্যান", "scan"}


def _screenshot_intent(tokens: list[str]) -> Plan | None:
    # v9 (reference port): "scan the screen" / "read the screen text" scan the screen and
    # return the text instantly — the verb IS the request, no action word needed.
    if set(tokens) & _SCAN_WORDS or ("লেখা" in tokens and any(t.startswith("স্ক্রিন") for t in tokens)):
        return _plan("take_screenshot", {}, "local intent: scan the screen text")
    if not any(t in {"স্ক্রিনশট", "screenshot"} for t in tokens):
        return None
    if not any(t in _SHOT_ACTIONS for t in tokens):
        return None
    return _plan("take_screenshot", {}, "local intent: save a screenshot")


def _explain_intent(tokens: list[str]) -> Plan | None:
    joined = " ".join(tokens)
    has_screen = ("স্ক্রিন" in joined or "screen" in joined
                  or "স্ক্রিনশট" in joined or "screenshot" in joined)
    if not has_screen:
        return None
    if not any(h in joined for h in _EXPLAIN_HINTS):
        # v13.11 field fix (user report 2026-12-24: "it still cannot SEE the
        # screen"): the plain view-phrasings people actually speak — "স্ক্রিন
        # দেখো", "স্ক্রিনটা দেখাও", "show the screen" — never matched any hint
        # (দেখো/দেখাও were deliberately kept out for screenshot-FILE requests),
        # so the command fell to the model, which had no voice path to the verb
        # and improvised. Rule: a BARE screen word (never স্ক্রিনশট/screenshot)
        # plus a view verb = describe what is on screen. "স্ক্রিনশট দেখাও"
        # still does not match (a screenshot file is a different request —
        # pinned by test_local_intents).
        view = any(t in _VIEW_WORDS or t.startswith(("দেখো", "দেখাও", "দেখিয়ে"))
                  for t in tokens)
        if not view or not any(_screenish(t) and not t.startswith("স্ক্রিনশট")
                               for t in tokens):
            return None
        if any(t.startswith("রেকর্ড") or t == "record" for t in tokens):
            return None                  # "স্ক্রিন রেকর্ড কর" is the recorder's job
    return _plan("explain_screenshot", {}, "local intent: describe what is on screen")


def _record_intent(tokens: list[str]) -> Plan | None:
    joined = " ".join(tokens)
    if not ("রেকর্ড" in joined or "record" in joined):
        return None
    if not ("স্ক্রিন" in joined or "screen" in joined):
        return None
    return _plan("record_screen", {"seconds": 6}, "local intent: short screen recording")


# ── v13.0 — vision-based screen control intents ──────────────────────────────
# "click on the Settings gear" / "সেটিংস আইকনে ক্লিক করো" → screen_click (R2 card
# follows; the gate shows exactly what will be clicked). Deliberately strict: the
# utterance must carry the explicit keyword AND a non-empty target — "click" alone
# ("do you click?") stays with the model, and negation already disarms everything.
_CLICK_WORDS = {"ক্লিক", "ক্লিকটা", "ক্লিক করো", "click", "tap", "চাপ", "চাপো", "প্রেস"}
_CLICK_NOISE = {"করো", "কর", "করে", "করেন", "করবেন", "দাও", "দে", "দেন", "একটু",
                "ক্লিক", "ক্লিকটা", "click", "tap", "চাপ", "চাপো", "প্রেস", "on", "the",
                "এ", "তে", "এতে", "টায়", "টার", "টা", "টি", "ওই", "ঐ", "সেই", "সেইটা",
                "ওটা", "ওইটা", "please", "just", "now"}


def _screenish(token: str) -> bool:
    """v13.11 — a word that names the SCREEN, not the target on it.

    "স্ক্রিনে ওই বাটনে চাপ দাও" must search for "ওই বাটনে", never for
    "স্ক্রিনে ওই বাটনে" — before this, the screen word rode into the target
    and the vision locate honestly failed to find a UI element by that name.
    "স্ক্রিনশট" is NOT screenish: a screenshot is a thing you can click.
    """
    if token.startswith("স্ক্রিন") and not token.startswith("স্ক্রিনশট"):
        return True
    return token in {"screen", "thescreen", "onscreen"}


def _click_intent(tokens: list[str]) -> Plan | None:
    if not any(t in _CLICK_WORDS or t.startswith("ক্লিক") for t in tokens):
        return None
    target = [t for t in tokens if t not in _CLICK_NOISE and t not in _FILLER
              and t not in _DRESS and not _screenish(t)]
    if not target:
        return None                      # "click" without a target → the model asks what
    text = " ".join(target)[:200]
    return _plan("screen_click", {"target": text},
                 "local intent: find this on the screen by vision and click it (runs on the user's instruction)")


# "type hello world" / "টাইপ করো hello world" → screen_type (runs on the user's instruction).
# Strict on purpose: English "type" must OPEN the utterance ("type of music" is not a
# command); the native-script keyword may appear anywhere. The text is kept verbatim.
# v13.9 field fix (user screenshot 2026-12-24): "write about Open Ai" and
# "write about bangladesh" were routed to screen_type — AURA asked for approval
# to TYPE "about open ai" ONTO THE SCREEN instead of writing the text the user
# asked for. "write …" is a request for CONTENT (an essay, a letter, an answer)
# and belongs to the model, never to a typing action. Only the explicit "type …"
# lead (and the native টাইপ) may plan screen_type; a content request that needs
# typing ("write this into the search box") still reaches the model, which has
# screen_type in its own tool list.
_TYPE_WORDS = {"টাইপ", "টাইপটা", "type", "লিখে"}
_TYPE_LEAD_NOISE = {"টাইপ", "টাইপটা", "করো", "কর", "করে", "দাও", "দে", "please", "the", "এ", "তে"}


def _type_intent(tokens: list[str]) -> Plan | None:
    if not tokens:
        return None
    native = any(t.startswith("টাইপ") for t in tokens)
    english = tokens[0] == "type" and len(tokens) >= 2
    if english and tokens[1] in ("of", "about"):
        return None        # "type of file is this" is a question, not a typing command
    if not (native or english):
        return None
    # v13.11: the screen word is WHERE to type, never part of the text —
    # "স্ক্রিনে hello টাইপ করো" must type "hello", not "স্ক্রিনে hello".
    rest = [t for t in tokens if t not in _TYPE_LEAD_NOISE and not _screenish(t)]
    if english:
        rest = [t for t in tokens[1:] if not _screenish(t)]
    if not rest:
        return None                      # "type" alone → the model asks what to type
    text = " ".join(rest)[:500]
    return _plan("screen_type", {"text": text},
                 "local intent: type this text (runs on the user's instruction)")


# ── v13.8 — spoken ordinals for the song list ("ফার্স্ট/সেকেন্ড/থার্ড গানটি চালাও") ──
# The user's standing requirement: an ordinal command must play THAT entry from the
# shown result list — deterministic and offline, never dependent on the model
# understanding an ordinal (or on the numbered list surviving in history).
_ORDINAL_WORDS = {
    "ফার্স্ট": 1, "ফার্সট": 1, "ফার্স্টের": 1, "ফার্সটের": 1, "ফার্স্টটা": 1,
    "প্রথম": 1, "প্রথমটা": 1, "১ম": 1, "first": 1, "1st": 1,
    "সেকেন্ড": 2, "সেকেন্ডের": 2, "সেকেন্ডটা": 2, "দ্বিতীয়": 2, "দ্বিতীয়টা": 2, "২য়": 2,
    "second": 2, "2nd": 2,
    "থার্ড": 3, "থার্ডের": 3, "থার্ডটা": 3, "তৃতীয়": 3, "তৃতীয়টা": 3, "৩য়": 3,
    "third": 3, "3rd": 3,
    "ফোর্থ": 4, "চতুর্থ": 4, "৪র্থ": 4, "fourth": 4, "4th": 4,
    "ফিফথ": 5, "পঞ্চম": 5, "৫ম": 5, "fifth": 5, "5th": 5,
}
_ORDINAL_MEDIA = {"গান", "গানটা", "গানটি", "গানগুলো", "song", "video", "ভিডিও", "ভিডিওটা",
                 "ভিডিওটি", "ট্র্যাক", "ট্র্যাকটা", "track"}
_ORDINAL_PLAY = {"চালাও", "চালাওতো", "চালান", "চালিয়ে", "চালো", "দাও", "দে", "দেখাও",
                 "বাজাও", "বাজান", "শোনাও", "শোনান", "play", "chalaw", "chalao", "chalalo"}


def ordinal_song_index(text: str) -> int | None:
    """1..5 when the utterance asks for the Nth song/video to be PLAYED, else None.

    Deliberately strict, exactly like every other local intent: an ordinal word AND a
    media word AND a play word must all be present, and one spoken negation anywhere
    ("থার্ড গানটা চালাও না") disarms the whole thing — same safety rule as local_plan.
    """
    if not isinstance(text, str) or not text.strip():
        return None
    toks = _tokens(text)
    if not toks or (_NEGATIONS & set(toks)):
        return None
    idx = None
    for t in toks:
        if t in _ORDINAL_WORDS:
            idx = _ORDINAL_WORDS[t]
            break
    if idx is None:
        return None
    has_media = any(t in _ORDINAL_MEDIA or t.startswith("গান") for t in toks)
    has_play = any(t in _ORDINAL_PLAY or t.startswith("চালা") for t in toks)
    return idx if (has_media and has_play) else None


_MEDIA_TOGGLE = {"থামাও", "থামা", "পজকরো", "পজ", "চালাও", "চালো", "play", "pause", "resume"}
_MEDIA_NEXT = (("পরের", "গান"), ("পরের", "ট্র্যাক"), ("পরের", "টা"), ("next",))
_MEDIA_PREV = (("আগের", "গান"), ("আগের", "ট্র্যাক"), ("আগের", "টা"), ("previous",))


def _has_phrase(tokens: list[str], phrase: tuple) -> bool:
    n = len(phrase)
    return any(tokens[i:i + n] == list(phrase) for i in range(len(tokens) - n + 1))
_MEDIA_NOISE = {"গান", "গানটা", "ভিডিও", "ভিডিওটা", "মিউজিক", "টা", "একটু", "করো", "কর", "দাও"}


def _media_intent(tokens: list[str]) -> Plan | None:
    """ "stop the song" / "next song" → media keys. A song NAME stays with the song family."""
    if any(t in {"রেকর্ড", "রেকর্ডিং", "record"} for t in tokens):
        return None                        # "stop the recording" is the recorder, not the player
    for phrase in _MEDIA_NEXT:
        if _has_phrase(tokens, phrase):
            return _plan("media_control", {"action": "next"}, "local intent: next track")
    for phrase in _MEDIA_PREV:
        if _has_phrase(tokens, phrase):
            return _plan("media_control", {"action": "previous"}, "local intent: previous track")
    if any(t in _MEDIA_TOGGLE for t in tokens):
        # "play the song Rupasagar" names a song → the song family owns it
        rest = [t for t in tokens if t not in _MEDIA_NOISE and t not in _MEDIA_TOGGLE and t not in _FILLER]
        if rest and ("চালাও" in tokens or "চালো" in tokens):
            return None
        return _plan("media_control", {"action": "play_pause"}, "local intent: toggle playback")
    return None


_REMEMBER_MARKERS = {"রাখো", "রেখো", "রাখবে", "রাখবেন", "রাখোন"}
_FORGET_PHRASES = (("ভুলে", "যাও"), ("ভুলে", "যাস"), ("মুছে", "ফেলো"), ("মুছে", "ফেল"), ("মুছো", "ফেলো"))
_REMEMBER_NOISE = {"আমাকে", "আমার", "যে", "কথাটা", "কথা", "টা", "এটা", "হিসেবে", "করে",
                   "please", "that", "my", "name", "is", "the", "কি", "কী"}


def _remember_intent(tokens: list[str]) -> Plan | None:
    """ "remember my name is Hridoy" AND "my name is Hridoy, remember it" → remember_memory.

    v8.1 bug fix: real people say the fact FIRST and "remember" LAST. The old code
    only kept the words AFTER the marker, so "my name is X, remember it" planned nothing
    and the model fallback (offline: dead) lost the memory entirely. Both sides of the
    marker are the content; the marker pair and the filler words are not."""
    idx = next((i for i, t in enumerate(tokens) if t in _REMEMBER_MARKERS), None)
    if idx is None:
        return None
    if not any(t in {"মনে", "মনের"} for t in tokens):
        return None
    noise = _FILLER | {"মনে", "মনের", "দাও", "দেন", "শুধু", "just", "only", "please"} \
        | _REMEMBER_MARKERS
    rest = [t for t in tokens if t not in noise]
    if not rest:
        return None
    text = " ".join(rest)[:400]
    return _plan("remember_memory", {"text": text, "kind": "fact"},
                 "local intent: the user explicitly asked to remember this")


def _forget_intent(tokens: list[str]) -> Plan | None:
    """ "forget …" → forget_memory (R2 card; only a single unambiguous match)."""
    joined = " ".join(tokens)
    hit = None
    for a, b in _FORGET_PHRASES:
        if a in tokens and b in tokens and tokens.index(a) < tokens.index(b):
            hit = tokens.index(b)
            break
        if a + b in joined:
            hit = next((i for i, t in enumerate(tokens) if t.startswith(a + b)), None)
            break
    if hit is None:
        return None
    rest = [t for t in tokens[hit + 1:] if t not in _FILLER]
    if not rest:
        return None
    return _plan("forget_memory", {"query": " ".join(rest)[:200]},
                 "local intent: the user explicitly asked to forget this (runs on the user's instruction)")


_RECALL_HINTS = {"মনে", "মনের", "স্মৃতি", "memory"}
_RECALL_BE = {"আছে", "আছো", "আছেন", "আছিস", "পড়ে", "পড়েছে", "পড়েন", "জানো", "জানেন"}


def _recall_intent(tokens: list[str]) -> Plan | None:
    """ "what is my name, do you remember?" → recall_memory — ask what is saved, locally (R0).

    v8.1: before this, a plain "do you remember?" question needed a live model just to look
    the answer up in the user's own store, so offline it said "no provider" instead
    of the fact. Read-only; a negation ("I do NOT remember") already disarmed the whole local
    path in `local_plan`, and save/forget phrases are matched earlier in the chain."""
    if not (set(tokens) & _RECALL_HINTS) or not (set(tokens) & _RECALL_BE):
        return None
    if any(t in _REMEMBER_MARKERS for t in tokens):
        return None
    if any(a in tokens and b in tokens for a, b in _FORGET_PHRASES):
        return None
    query = " ".join(tokens)[:200]
    if len(query.strip()) < 2:
        return None
    return _plan("recall_memory", {"query": query},
                 "local intent: look up what the user saved about this")


_WIFI_CONNECT_NOISE = {"ওয়াইফাই", "ওয়াই-ফাই", "wifi", "wi-fi", "কানেক্ট", "কানেকশন",
                       "connect", "connection", "করো", "কর", "হও", "হোন", "to", "the",
                       "my", "please", "না", "নেই", "তে", "তেই", "এ", "য়", "কে", "মধ্যে",
                       "দিয়ে", "টায়", "র"}
_WIFI_LIST_HINTS = {"কোন", "কোনগুলো", "কোনগুলো", "তালিকা", "list", "networks",
                    "নেটওয়ার্ক", "নেটওয়ার্কগুলো", "আছে", "available", "দেখাও", "দেখা"}


def _wifi_connect_intent(tokens: list[str]) -> Plan | None:
    """ "connect to the home wifi" → join the SAVED profile (runs on the user's instruction).
    A bare "connect to wifi" (no network named) stays with the radio family's
    settings flow — only an utterance that NAMES a network comes here."""
    joined = " ".join(tokens)
    if not ("কানেক্ট" in joined or "কানেকশন" in joined or "connect" in joined):
        return None
    if not ("ওয়াইফাই" in joined or "ওয়াই-ফাই" in joined or "wifi" in joined):
        return None
    ssid_tokens = [t for t in tokens
                   if t not in _WIFI_CONNECT_NOISE and t not in _FILLER and t not in _DRESS
                   and not t.startswith(("ওয়াইফাই", "ওয়াই-ফাই", "ওয়াইফাইয়", "wifi"))]
    if not ssid_tokens:
        return None
    ssid = " ".join(ssid_tokens)[:32]
    return _plan("connect_wifi", {"ssid": ssid},
                 "local intent: join a saved Wi-Fi profile (runs on the user's instruction)")


def _wifi_list_intent(tokens: list[str]) -> Plan | None:
    joined = " ".join(tokens)
    if not ("ওয়াইফাই" in joined or "ওয়াই-ফাই" in joined or "wifi" in joined):
        return None
    if any(t in {"কানেক্ট", "কানেকশন", "connect"} for t in tokens):
        return None                        # the connect family owns that shape
    if not any(t in _WIFI_LIST_HINTS for t in tokens):
        return None
    return _plan("list_wifi_networks", {}, "local intent: list visible Wi-Fi networks")


def _radio_intent(tokens: list[str]) -> Plan | None:
    joined = " ".join(tokens)
    if any(s in joined for s in _SETTINGS_WORDS):
        return None                       # "wifi in settings…" — navigation + change is model work
    wifi = "ওয়াইফাই" in joined or "ওয়াই-ফাই" in joined or "wifi" in joined or "wi-fi" in joined
    bt = "ব্লুটুথ" in joined or "bluetooth" in joined
    if not (wifi or bt):
        return None
    if not any(t in _RADIO_ON + _RADIO_OFF for t in tokens):
        return None
    enabled = not any(t in _RADIO_OFF for t in tokens)
    steps = []
    if enabled and any(t in {"কানেক্ট", "কানেকশন", "connect"} for t in tokens):
        steps.append(PlanStep(verb="open_windows_settings",
                              args={"section": "wifi" if wifi else "bluetooth"},
                              why="local intent: open the radio's settings page"))
    steps.append(PlanStep(verb="set_wifi_state" if wifi else "set_bluetooth_state",
                          args={"enabled": enabled},
                          why="local intent: radio switch (runs on the user's instruction)"))
    return Plan(steps=steps, source="local")


def _google_intent(tokens: list[str]) -> Plan | None:
    if not any(t in {"গুগল", "google"} or t.startswith("গুগল") for t in tokens):
        return None
    if not any(t in _GOOGLE_SEARCH for t in tokens):
        return None
    query_tokens = [t for t in tokens
                    if not (t in {"গুগল", "google"} or t.startswith("গুগল"))
                    and t not in _GOOGLE_SEARCH
                    and t not in _FILLER and t not in {"করো", "কর", "দেখাও"}]
    if query_tokens:
        url = "https://www.google.com/search?q=" + quote_plus(" ".join(query_tokens))
    else:
        url = "https://www.google.com"
    return _plan("open_url", {"url": url}, "local intent: Google search")




# ── v13.15 everyday intents (the "add all 14" round) ────────────────────────
# Deterministic, offline, each demanding its own explicit keyword — the model
# planner still handles everything fancier. Runs travel the same policy gate.

_LOCK_WORDS = {"লক", "লকটা", "লকটি", "lock"}
_WINDOW_WORDS = {"window", "windows", "উইন্ডো", "উইন্ডোজ", "উইন্ডোটা", "windowটা"}
_WINDOW_LIST = {"কোন", "লিস্ট", "list", "দেখাও", "show", "খোলা", "আছে"}


def _lock_intent(tokens: list[str]) -> Plan | None:
    """ "pc lock করো" → lock_pc. Exact word only — "unlock"/"unblock" never match."""
    if any(t in _LOCK_WORDS for t in tokens):
        return _plan("lock_pc", {}, "local intent: lock the PC now")
    return None


def _windows_list_intent(tokens: list[str]) -> Plan | None:
    """ "কোন কোন window খোলা আছে?" → list_windows (browser tabs have their own family)."""
    if any(t in _TAB_HINTS for t in tokens):
        return None
    if any(t in _WINDOW_WORDS for t in tokens) and any(t in _WINDOW_LIST for t in tokens):
        return _plan("list_windows", {}, "local intent: list the open windows")
    return None


_CLIP_READ = {"কী", "কি", "আছে", "বলো", "দেখাও", "পড়ো", "read", "show", "what"}


def _clipboard_read_intent(tokens: list[str]) -> Plan | None:
    """ "clipboard-এ কী আছে?" → get_clipboard."""
    if "clipboard" in tokens and any(t in _CLIP_READ for t in tokens):
        return _plan("get_clipboard", {}, "local intent: read the clipboard")
    return None


_FIND_TRIGGERS = {"খুঁজে", "খুঁজো", "খোঁজ", "find", "খুঁজ"}


def _find_file_intent(tokens: list[str]) -> Plan | None:
    """ "report.pdf খুঁজে দাও" → search_files. The query is what remains after
    the trigger and dressing words; nothing left → the model decides."""
    if not any(t in _FIND_TRIGGERS for t in tokens):
        return None
    query = [t for t in tokens if t not in _FIND_TRIGGERS
             and t not in _FILLER and t not in _DRESS and t != "আমার"]
    if not query:
        return None
    return _plan("search_files", {"query": " ".join(query)[:120]},
                 "local intent: find a file by name")


_MATH_STRIP = ("কত হয়", "কত", "হয়", "calculate", "ক্যালকুলেট", "হিসাব", "করো",
               "করেন", "বলো", "বল", "প্লিজ", "please", "বের", "করে", "দাও")
_MATH_RE = re.compile(r"^[0-9\s\.\+\-\*/%\(\)]+$")


def _calculate_goal(goal: str) -> Plan | None:
    """Pure-math utterances ("45*12 কত হয়?", "calculate (3+4)/2") → calculate.

    Parses the RAW goal (not _tokens, which strips parentheses). Only fires
    when, after removing the question dressing, nothing but arithmetic is
    left — digits plus at least one operator."""
    s = goal.translate(_BN_DIGITS).lower()
    s = s.replace("×", "*").replace("÷", "/").replace("−", "-")
    for w in _MATH_STRIP:
        s = s.replace(w, " ")
    s = s.strip().strip("?।.! ")
    expr = " ".join(s.split())
    if len(expr) < 3 or not _MATH_RE.match(expr):
        return None
    if not any(c.isdigit() for c in expr) or not any(c in "+-*/%" for c in expr):
        return None
    return _plan("calculate", {"expression": expr[:200]},
                 "local intent: exact arithmetic, offline")


_REMIND_MARKERS = ("মনে করিয়ে", "মনে করিয়ে", "মনে করায়ে", "mone koriye",
                   "mone koray", "remind")
_REMIND_NOISE = {"মনে", "করিয়ে", "করিয়ে", "করায়ে", "দিও", "দাও", "একটু", "জরা",
                 "আমাকে", "আমায়", "করো", "করেন", "প্লিজ", "please", "remind",
                 "me", "to", "mone", "koriye", "koray", "dio", "dao", "por", "পর"}
_MIN_RE = re.compile(r"(\d{1,5})\s*(মিনিট|minutes|minute|mins|min)")
_CLOCK_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")


def _reminder_goal(goal: str) -> Plan | None:
    """ "৫ মিনিট পর ওষুধ খেতে মনে করিয়ে দিও" / "remind me in 10 minutes to call" /
    "সকাল ৯:৩০-এ মনে করিয়ে দিও" → set_reminder. Needs an explicit reminder
    marker AND a time (minutes or a clock); the leftover words are the text."""
    s = goal.translate(_BN_DIGITS).lower()
    if not any(m in s for m in _REMIND_MARKERS):
        return None
    args: dict = {}
    m = _MIN_RE.search(s)
    if m:
        args["in_minutes"] = int(m.group(1))
        s = s[:m.start()] + " " + s[m.end():]
    else:
        c = _CLOCK_RE.search(s)
        if not c:
            return None
        args["at"] = f"{int(c.group(1)):02d}:{c.group(2)}"
        s = s[:c.start()] + " " + s[c.end():]
    text = " ".join(t for t in s.split() if t not in _REMIND_NOISE
                    and t not in _DRESS and t not in ("in", "at", "minutes", "minute"))
    if not text:
        return None
    return _plan("set_reminder", {"text": text[:200], **args},
                 "local intent: set a reminder")


def local_plan(goal: str) -> Plan | None:
    """A one-step plan for a pure local command, or None → the model decides."""
    if not isinstance(goal, str) or not goal.strip():
        return None

    tokens = _tokens(goal)
    if not tokens:
        return None
    # one negation anywhere disarms everything local
    if _NEGATIONS & set(tokens):
        return None

    # 1) a bare link, opened only when nothing but dressing words surrounds it
    match = _URL_RE.search(goal)
    if match:
        url = match.group(0).rstrip(".,!?;:")
        surroundings = _URL_RE.sub(" ", goal)
        if not _reduce(_tokens(surroundings)):
            return _plan("open_url", {"url": url},
                         "local intent: open the link the user pasted")

    browser = _browser_open_intent(goal, tokens)
    if browser is not None:
        return browser

    # v7.9: greetings answer instantly offline; diagnostics too
    chatter = _chatter_intent(goal)
    if chatter is not None:
        return chatter
    diag = _diagnostic_intent(goal)
    if diag is not None:
        return diag
    app = _app_intent(tokens)
    if app is not None:
        return app

    # 2) pattern families — each demands its own explicit keyword + action word.
    # Google first: an explicit "search" request wins over the weather/song reading of
    # the same words ("google search weather dhaka" is a search, not a forecast).
    # v13.15: goal-string intents first — parentheses (math) and clock times
    # do not survive _tokens, so calculate/reminder parse the raw goal.
    calc = _calculate_goal(goal)
    if calc is not None:
        return calc
    rem = _reminder_goal(goal)
    if rem is not None:
        return rem
    for intent in (_remember_intent, _forget_intent, _recall_intent, _song_intent, _media_intent, _volume_intent,
                   _brightness_intent, _tabs_intent, _windows_list_intent, _clipboard_read_intent,
                   _lock_intent, _click_intent, _type_intent,
                   _google_intent, _weather_intent, _screenshot_intent, _explain_intent,
                   _record_intent, _wifi_connect_intent, _radio_intent, _wifi_list_intent,
                   _find_file_intent):
        plan = intent(tokens)
        if plan is not None:
            return plan

    # 3) exact target after dressing-stripped normalisation
    core = _reduce(list(tokens))
    if not core:
        return None
    hit = _TARGETS.get(core)
    if hit is None:
        return None
    verb, args = hit
    return _plan(verb, args, f"local intent: {core!r} needs no cloud model")
