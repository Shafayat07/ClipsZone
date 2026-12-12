"""Word lists used by the local judge and the captions (multi-language where it matters)."""
from __future__ import annotations

import re

STOP = set("""a an the and or but if so of to in on at for from by with as is are was were be been
being am i me my mine you your yours he him his she her hers it its we us our they them their this
that these those there here what which who whom whose when where why how all any both each few more
most other some such no nor not only own same than too very can will just don't should now do does did
doing have has had having would could got get gonna wanna like yeah yes okay ok oh um uh really
literally actually right know think going go one two thing things way lot""".split())

# Reaction / laughter tokens in several languages (Whisper writes laughter as text).
LAUGH = re.compile(r"\b(ha(ha)+|he(he)+|lol|lmao|lmfao|jaja(ja)*|kkkk+|rsrs+|xaxa+|hihi+|"
                   r"\(laughs?\)|\[laughter\]|\(laughter\)|laughing)\b", re.I)

# Extra hype phrases beyond English (romanised where the language uses another script).
MULTI_HYPE = {
    # Spanish / Portuguese
    "no puede ser": 3, "qué": 1, "dios mío": 3, "increíble": 2, "vamos": 2, "nossa": 2,
    "caramba": 2, "meu deus": 3, "não acredito": 3,
    # Hindi / Urdu (romanised)
    "kya baat": 2, "arre": 1.5, "bhai": 1.5, "kya": 1, "pagal": 1.5, "mast": 1,
    # Bengali (native script and romanised)
    "ভাই": 1.5, "কি": 1, "বাপরে": 3, "আরে": 1.5, "অসাধারণ": 2, "vai": 1.5, "bapre": 3,
}

PROFANITY = {
    "fuck", "fucking", "fucked", "fucker", "motherfucker", "shit", "shitty", "bullshit", "bitch",
    "bitches", "ass", "asshole", "dick", "pussy", "cunt", "bastard", "damn", "goddamn", "nigga",
    "nigger", "faggot", "slut", "whore", "retard", "retarded", "cock", "wtf", "stfu",
}

# Words that get an emoji next to them in captions (Submagic / CapCut auto-emoji look).
EMOJI = {
    "money": "💰", "cash": "💰", "rich": "💰", "dollars": "💵", "million": "💸", "billion": "💸",
    "fire": "🔥", "insane": "🤯", "crazy": "🤯", "mind": "🤯", "dead": "💀", "died": "💀",
    "kill": "💀", "killed": "💀", "laugh": "😂", "funny": "😂", "haha": "😂", "lmao": "😂",
    "love": "❤️", "heart": "❤️", "sad": "😢", "cry": "😭", "crying": "😭", "angry": "😡",
    "mad": "😡", "win": "🏆", "won": "🏆", "winner": "🏆", "lose": "😩", "lost": "😩",
    "goal": "⚽", "car": "🚗", "food": "🍔", "eat": "🍔", "time": "⏰", "brain": "🧠",
    "smart": "🧠", "think": "🤔", "why": "🤔", "secret": "🤫", "girl": "👧", "baby": "👶",
    "god": "🙏", "pray": "🙏", "gym": "💪", "strong": "💪", "scared": "😱", "scary": "😱",
    "shocked": "😱", "wow": "😮", "no way": "😳", "what": "😳", "game": "🎮", "music": "🎵",
    "phone": "📱", "world": "🌍", "boom": "💥", "rocket": "🚀", "fast": "⚡", "cold": "🥶",
    "hot": "🥵", "king": "👑", "queen": "👑", "goat": "🐐", "cap": "🧢", "100": "💯",
}

# Clip categories and the words/signals that point to them.
CATEGORY_WORDS = {
    "funny": ["haha", "lol", "lmao", "funny", "joke", "laughing", "bruh", "dead", "crying",
              "stop", "jaja", "kkkk"],
    "rage": ["fuck", "shit", "angry", "mad", "why", "stupid", "trash", "bro what", "are you serious",
             "hate", "worst"],
    "shock": ["no way", "what the", "oh my god", "holy", "wait", "insane", "crazy", "unbelievable",
              "how", "impossible"],
    "clutch": ["clutch", "let's go", "lets go", "win", "won", "1v", "ace", "goal", "gg", "dub",
               "victory", "kill", "headshot"],
    "story": ["so i", "one time", "i remember", "back when", "and then", "story", "happened",
              "years ago", "my dad", "my mom"],
    "hot_take": ["the truth", "honestly", "nobody", "everyone", "the problem", "you need",
                 "stop", "never", "always", "the reason", "here's why", "i believe"],
    "wholesome": ["love", "thank you", "proud", "family", "cry", "happy", "beautiful", "best friend"],
}

# Hook templates per category. {name} = creator name (may be empty), {quote} = best short line.
HOOKS = {
    "funny": ["{name} couldn't stop laughing 😂", "WAIT FOR IT 💀", "Bro was NOT ready 😭",
              "This had me crying 😂"],
    "rage": ["{name} LOST IT 😡", "He was NOT happy 💀", "This made {name} RAGE"],
    "shock": ["Nobody expected this 😳", "{name} couldn't believe it", "Wait... WHAT? 😳"],
    "clutch": ["The most INSANE clutch 🔥", "{name} did the impossible", "Watch till the end 🔥"],
    "story": ["\"{quote}\"", "{name} told the craziest story", "This story is insane..."],
    "hot_take": ["\"{quote}\"", "{name}'s hottest take 🔥", "Nobody talks about this"],
    "wholesome": ["This is so wholesome ❤️", "{name} had the best reaction ❤️"],
    "other": ["\"{quote}\"", "Watch till the end 👀", "{name} said WHAT? 😳", "Wait for it... 👀",
              "This escalated quickly 😳", "Nobody saw this coming 😳", "Look closely 👀",
              "How did this happen? 🤯", "The ending though 💀"],
}

# Sentence-style upload titles (title_format "sentence"): a plain sentence, no pipes, and
# write_text adds exactly one emoji. {topic} = the show/movie/video topic, {name} = creator.
SENTENCE_TITLES = {
    "funny": ["{name} was not ready for this", "He really said that with a straight face",
              "Nobody in the room could keep it together", "This is the funniest {topic} moment"],
    "rage": ["He finally snapped and nobody saw it coming", "You could feel the tension in this one",
             "{name} completely lost it here"],
    "shock": ["Nobody expected this to happen", "He realised it too late",
              "This {topic} scene still gives me chills", "The moment everything changed"],
    "clutch": ["He did what nobody else could", "This is why nobody messes with him",
               "{topic} had no business going this hard"],
    "story": ["He waited years for this moment", "The story behind this is insane",
              "{name} told the craziest story"],
    "hot_take": ["He said what everyone was thinking", "{name} said it with his whole chest"],
    "wholesome": ["This one hits different", "The way he cared about them"],
    "other": ["He knew exactly what he was doing", "That look said everything",
              "This is why nobody messes with him", "The moment he stopped holding back",
              "He didn't come to play", "Nobody talks about this {topic} moment",
              "This {topic} scene goes too hard", "He was never the villain"],
}

# Streamer formula (title_format "streamer"): "<Creator> <what happened> <emoji> #creator".
STREAMER_TITLES = {
    "funny": ["{name} couldn't stop laughing at this", "{name} was NOT ready for this",
              "Chat made {name} lose it", "{name} broke character on stream"],
    "rage": ["{name} rage quit after this", "{name} completely lost it on stream",
             "{name} was so mad at chat"],
    "shock": ["{name} couldn't believe what happened", "{name} saw something he shouldn't have",
              "{name} was speechless after this"],
    "clutch": ["{name} pulled off the impossible", "{name} hit the craziest play live"],
    "story": ["{name} told the craziest story on stream", "{name} finally explained what happened"],
    "hot_take": ["{name} said what nobody else would", "{name} gave his honest opinion"],
    "wholesome": ["{name} had the best reaction", "{name} made a fan's day"],
    "other": ["{name} can't believe what chat did", "{name} did NOT expect this",
              "This happened live on {name}'s stream", "{name} got caught off guard",
              "{name} had the funniest reaction"],
}

FILLER_START = re.compile(r"^(and|but|so|because|cause|cuz|um+|uh+|like|or|then|also|which|"
                          r"he|she|it|they|that|this|those|these|him|her|them)\b", re.I)


def words_only(text: str) -> list[str]:
    return re.findall(r"[\w']+", text.lower())


def keywords(text: str, n: int = 4) -> list[str]:
    counts: dict[str, int] = {}
    for w in words_only(text):
        if len(w) > 3 and w not in STOP and not w.isdigit() and w not in PROFANITY:
            counts[w] = counts.get(w, 0) + 1
    return [w for w, _ in sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0])))[:n]]


def censor(word: str) -> str:
    core = re.sub(r"[^\w']", "", word).lower()
    if core in PROFANITY or any(core.startswith(p) for p in ("fuck", "shit", "bitch", "nigg")):
        return word[0] + "*" * max(1, len(word) - 1) if len(word) > 1 else "*"
    return word


def is_profane(word: str) -> bool:
    return censor(word) != word
