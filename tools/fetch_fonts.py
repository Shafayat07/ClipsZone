"""Download the open-licensed (SIL OFL) caption fonts ClipsZone uses.

These are the free equivalents of the fonts clipping channels use most:
  Montserrat Black / ExtraBold  -> the "Hormozi / podcast clip" caption font
  Anton, Bebas Neue             -> condensed movie / series title fonts
  Luckiest Guy, Bangers         -> free stand-ins for Komika Axis (meme / MrBeast-style)
  Poppins Black                 -> clean bold subtitle font
Run:  python tools/fetch_fonts.py
"""
import pathlib
import urllib.request

FONTS = {
    "Montserrat-Black.ttf": "https://raw.githubusercontent.com/JulietaUla/Montserrat/master/fonts/ttf/Montserrat-Black.ttf",
    "Montserrat-ExtraBold.ttf": "https://raw.githubusercontent.com/JulietaUla/Montserrat/master/fonts/ttf/Montserrat-ExtraBold.ttf",
    "Anton-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/anton/Anton-Regular.ttf",
    "BebasNeue-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/bebasneue/BebasNeue-Regular.ttf",
    "LuckiestGuy-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/apache/luckiestguy/LuckiestGuy-Regular.ttf",
    "Bangers-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/bangers/Bangers-Regular.ttf",
    "Poppins-Black.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-Black.ttf",
    "Poppins-ExtraBold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-ExtraBold.ttf",
}

DEST = pathlib.Path(__file__).resolve().parent.parent / "assets" / "fonts"


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    for name, url in FONTS.items():
        out = DEST / name
        if out.exists() and out.stat().st_size > 10_000:
            print(f"ok   {name}")
            continue
        print(f"get  {name}")
        with urllib.request.urlopen(url, timeout=60) as r:
            out.write_bytes(r.read())


if __name__ == "__main__":
    main()
