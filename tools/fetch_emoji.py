"""Download colour emoji images (Twemoji, CC-BY 4.0) for every emoji ClipsZone uses.

libass (the subtitle renderer) can only draw emoji in black and white, so colour emoji are
overlaid as images instead.   Run:  python tools/fetch_emoji.py
"""
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from clipszone import textkit  # noqa: E402
from clipszone.emoji import emoji_code, find_emoji  # noqa: E402

DEST = ROOT / "assets" / "emoji"
SVG = "https://raw.githubusercontent.com/jdecked/twemoji/main/assets/svg/{}.svg"
PNG = "https://raw.githubusercontent.com/jdecked/twemoji/main/assets/72x72/{}.png"
SIZE = 160


def all_emoji() -> set[str]:
    found = set(textkit.EMOJI.values())
    for opts in textkit.HOOKS.values():
        for o in opts:
            found.update(find_emoji(o))
    return found


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    for e in sorted(all_emoji()):
        code = emoji_code(e)
        out = DEST / f"{code}.png"
        if out.exists():
            continue
        try:
            with urllib.request.urlopen(SVG.format(code), timeout=30) as r:
                svg = r.read()
            try:   # sharp 160 px render if cairosvg is installed, else the 72 px PNG
                import cairosvg
                cairosvg.svg2png(bytestring=svg, write_to=str(out), output_width=SIZE,
                                 output_height=SIZE)
            except Exception:  # noqa: BLE001
                with urllib.request.urlopen(PNG.format(code), timeout=30) as r:
                    out.write_bytes(r.read())
            print("get", e, code)
        except Exception as ex:  # noqa: BLE001
            print("miss", e, code, ex)


if __name__ == "__main__":
    main()
