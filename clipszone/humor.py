"""Comedy timing: what kind of moment this is, and the sound and music cues that sell it.

Clipping channels don't run one music bed under the whole Short. They leave the talking
clean and drop a sound or a few seconds of music exactly where the moment lands: a record
scratch and a sad trombone on a fail, an air horn and a bass drop on a hype play, a
"dun dun dun" on a shocking line, a few seconds of goofy music after a funny one, tension
music while something builds up.

classify() reads the words around the peak, the live chat that followed it and viewers'
comments; plan() turns the kind of moment into timed SFX, music cues and a reaction emoji.
"""
from __future__ import annotations

import re

KINDS = ("funny", "fail", "hype", "shock", "sad")

PATTERNS = {
    "funny": r"\b(ha(ha)+|lol+|lmao+|lmfao|kekw|icant|omegalul|bruh+|bro what|i'?m (dead|crying)|"
             r"stop+ it|goofy|funny|hilarious)\b|😂|🤣|💀|😭|☠",
    "fail": r"(^|\s)(l+|ratio)(\s|$)|\b(no+o+|oh no+|nah+ bro|fail\w*|fell|fall|missed|embarrass\w*|"
            r"cooked|aura loss|-?\d+ aura|bad luck|took the l|down bad|why (did|would) (he|you))\b|🤦|😬",
    "hype": r"(^|\s)w+(\s|$)|\b(let'?s go+|insane|goat|sheesh|clutch|w (speed|rizz)|aura|crazy|pog\w*|"
            r"cinema|peak|unreal|dunk|goal|he did it)\b|🔥|🐐|🥶|💯",
    "shock": r"\b(what+|no way|wait+|bro said|wtf|huh+|are you serious|he said what|did he just|"
             r"yo+)\b|😳|😮|😱|‼",
    "sad": r"\b(rip|sad|sorry|miss (you|him|her)|goodbye|cry(ing)? for real|heartbreaking)\b|💔|😢|🥺",
}

REACTIONS = {"funny": ["💀", "😭", "😂"], "fail": ["😭", "💀"], "hype": ["🔥", "🥶", "🐐"],
             "shock": ["😳", "😱", "👀"], "sad": ["😢"]}

# Several ways to sell each kind of moment, like an editor who doesn't repeat themselves:
# (sfx before/at/after the moment, music cue (mood, start relative to impact|"after", length, dB)).
RECIPES = {
    "funny": [
        {"sfx": [(0.45, "boing")], "cue": ("funny", "after", 7.0, -15)},
        {"sfx": [], "cue": ("funny", "after", 6.0, -14)},                       # vine boom + music
        {"sfx": [(-0.05, "scratch")], "cue": ("funny", "after", 8.0, -15), "no_boom": True},
    ],
    "fail": [
        {"sfx": [(-0.05, "scratch"), (0.35, "trombone")], "cue": ("sad", "after+1.8", 6.0, -16), "no_boom": True},
        {"sfx": [], "cue": ("sad", "after", 7.0, -14)},                         # boom, then sad violin
        {"sfx": [(0.3, "trombone")], "cue": None, "no_boom": True},
    ],
    "hype": [
        {"sfx": [(-1.6, "riser"), (0.0, "airhorn")], "cue": ("hype", 0.0, 8.0, -13)},
        {"sfx": [(-1.6, "riser")], "cue": ("phonk", 0.0, 8.0, -12)},
        {"sfx": [(0.0, "airhorn")], "cue": ("funk", 0.0, 8.0, -13)},
    ],
    "shock": [
        {"sfx": [(0.0, "dun")], "cue": ("suspense", -4.5, 4.5, -18), "no_boom": True},
        {"sfx": [(-0.05, "scratch")], "cue": ("suspense", -4.0, 4.0, -18), "no_boom": True},
        {"sfx": [(-1.6, "riser")], "cue": ("suspense", "after", 5.0, -17)},
    ],
    "sad": [
        {"sfx": [], "cue": ("sad", -1.5, 9.0, -15)},
        {"sfx": [], "cue": ("sad", -3.0, 10.0, -16)},
    ],
}

# Caption looks an editor rotates between so a batch doesn't look copy-pasted.
CAPTION_LOOKS = ("glow", "box", "pop")


def recipe(kind: str, variant: int) -> dict:
    opts = RECIPES.get(kind) or [{"sfx": [], "cue": None}]
    return opts[variant % len(opts)]


def classify(text: str = "", chat: list[str] | None = None, quotes: list[str] | None = None) -> str:
    """The kind of moment ("" when nothing stands out). Chat and comments weigh more than
    the speaker's own words: they're the audience telling you what was funny."""
    scores = {k: 0.0 for k in KINDS}
    low = (text or "").lower()
    for k, rx in PATTERNS.items():
        scores[k] += 1.0 * len(re.findall(rx, low))
    for weight, msgs in ((1.0, chat or []), (2.0, quotes or [])):
        for m in msgs:
            ml = (m or "").lower()
            for k, rx in PATTERNS.items():
                if re.search(rx, ml):
                    scores[k] += weight
    best = max(KINDS, key=lambda k: scores[k])
    # "what" alone is cheap; funny/fail win a near tie because they need the comedy cue
    if best == "shock" and max(scores["funny"], scores["fail"]) >= scores["shock"] * 0.7:
        best = "funny" if scores["funny"] >= scores["fail"] else "fail"
    # laughing at someone's fail ("LMAO", "L", "aura loss") is a fail, not a joke
    if best == "funny" and scores["fail"] >= max(2.0, scores["funny"] * 0.75):
        best = "fail"
    return best if scores[best] >= 2 else ""


# Hooks that say what kind of moment is coming, the way clippers title the top of a Short.
# No pronouns: we don't know the streamer's.
KIND_HOOKS = {
    "fail": ["{name} took the biggest L 😭", "{name} lost ALL the aura here 💀",
             "This went SO wrong 😭", "Chat couldn't believe this L 💀"],
    "funny": ["{name} couldn't stop laughing 😭", "Chat was NOT ready for this 💀",
              "{name} really said this 😭", "This had chat crying 😂"],
    "hype": ["{name} actually did it 🔥", "Nobody thought this would work 🥶",
             "Chat went CRAZY for this 🔥", "{name} is on another level 🐐"],
    "shock": ["{name} was NOT expecting this 😳", "Nobody saw this coming 😱",
              "Wait for it... 😳", "Chat froze after this 😳"],
    "sad": ["This one actually hurts 💔", "{name} wasn't ready for this 😢"],
}


def hook_for(kind: str, name: str, variant: int, used: set[str] | None = None) -> str:
    """A hook for a `kind` moment, different per clip ("" for an unknown kind)."""
    opts = [h for h in KIND_HOOKS.get(kind, []) if name or "{name}" not in h]
    fresh = [h for h in opts if h.format(name=name).lower() not in (used or set())] or opts
    if not fresh:
        return ""
    return fresh[variant % len(fresh)].format(name=name)


def plan(kind: str, impact: float | None, out_dur: float, hold: float = 0.0,
         variant: int = 0) -> dict:
    """Timed cues for a moment of `kind` landing at output time `impact`.
    `hold` = seconds the frame is frozen/replayed after the impact (impact freeze);
    `variant` picks one of several recipes, so clips of one batch are edited differently.
    Returns {"sfx": [(t, name)], "cues": [{"mood", "at", "dur", "db"}], "emoji": str|None,
    "replace_boom": bool, "kind": str}."""
    out = {"sfx": [], "cues": [], "emoji": None, "replace_boom": False, "kind": kind}
    if not kind or impact is None or out_dur < 4:
        return out
    r = recipe(kind, variant)
    after = impact + max(hold, 0.3)
    out["sfx"] = [(round(impact + dt, 3), n) for dt, n in r["sfx"]]
    out["sfx"] = [(a, n) for a, n in out["sfx"] if 0 <= a < out_dur - 0.3]
    out["replace_boom"] = bool(r.get("no_boom"))
    if r.get("cue"):
        mood, at, dur, db = r["cue"]
        if at == "after":
            at = after
        elif isinstance(at, str) and at.startswith("after+"):
            at = after + float(at[6:])
        else:
            at = impact + at
        at = max(0.0, at)
        dur = min(dur, out_dur - at - 0.2)
        if dur >= 1.5:
            out["cues"].append({"mood": mood, "at": round(at, 3), "dur": round(dur, 3), "db": db})
    em = REACTIONS.get(kind) or []
    out["emoji"] = em[variant % len(em)] if em else None
    return out
