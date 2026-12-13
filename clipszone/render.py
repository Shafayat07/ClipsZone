"""Render one vertical Short with ffmpeg: reframe, jump cuts, captions, colour emoji, hook,
zoom punches, music bed with ducking, SFX, bleeps, loudness normalisation (-14 LUFS)."""
from __future__ import annotations

import dataclasses
import pathlib
import subprocess

from . import config
from . import music as music_lib
from .reframe import TOP_H, Plan
from .sfx import ensure_sfx
from .styles import Style

AUDIO_EXT = music_lib.AUDIO_EXT


def _fesc(p: str) -> str:
    return "'" + p.replace("\\", "/").replace("'", r"'\''").replace(":", r"\:") + "'"


def pick_music(mood: str, seed: str = "", index: int = 0) -> pathlib.Path | None:
    """Deterministic track for a mood (see music.pick). Kept for callers of the old API."""
    t = music_lib.pick(mood, seed, index)
    return t.path if t else None


def _between(ranges: list[tuple[float, float]]) -> str:
    return "+".join(f"between(t\\,{a:.3f}\\,{b:.3f})" for a, b in ranges)


def _video_chain(plan: Plan, W: int, H: int, src: str) -> str:
    if plan.layout in ("split", "duo"):
        top_h = TOP_H if plan.layout == "split" else H // 2
        cx, cy, cw, ch = plan.cam_rect
        gx, gy, gw, gh = plan.game_rect
        return (f"[{src}]split=2[cam][game];"
                f"[cam]crop={cw}:{ch}:{cx}:{cy},scale={W}:{top_h}:flags=lanczos,setsar=1[top];"
                f"[game]crop={gw}:{gh}:{gx}:{gy},scale={W}:{H - top_h}:flags=lanczos,setsar=1[bot];"
                f"[top][bot]vstack=inputs=2,"
                f"drawbox=x=0:y={top_h - 3}:w={W}:h=6:color=black@0.9:t=fill[base]")
    if plan.layout == "crop":
        crop_w = int(plan.src_h * W / H) // 2 * 2
        if crop_w > plan.src_w:                # vertical-ish source
            return (f"[{src}]scale={W}:{H}:force_original_aspect_ratio=increase,"
                    f"crop={W}:{H},setsar=1[base]")
        segs = plan.crop_segments or [(0, 1e9, (plan.src_w - crop_w) // 2)]
        expr = str(segs[-1][2])
        for a, b, x in reversed(segs[:-1]):
            expr = f"if(lt(t\\,{b:.3f})\\,{x}\\,{expr})"
        return (f"[{src}]crop={crop_w}:{plan.src_h}:x='{expr}':y=0,"
                f"scale={W}:{H}:flags=lanczos,setsar=1[base]")
    # blur_fit
    return (f"[{src}]split=2[bgs][fgs];"
            f"[bgs]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},"
            f"gblur=sigma=12,eq=brightness=-0.12:saturation=1.25,scale={W}:{H}[bg];"
            + (f"[fgs]scale={int(W * plan.zoom) // 2 * 2}:-2:flags=lanczos,crop={W}:ih[fg];"
               if plan.zoom > 1.01 else f"[fgs]scale={W}:-2:flags=lanczos[fg];") +
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[base]")


# Colour looks (ffmpeg filters). "auto" in a style is resolved per clip by look_for_mood().
LOOKS = {
    "cinema": "colorbalance=rs=-0.06:bs=0.07:rh=0.07:gh=0.01:bh=-0.07,eq=contrast=1.1:saturation=1.05",
    "sad": "colorbalance=rs=-0.04:bs=0.08:bm=0.04:rh=-0.02:bh=0.03,eq=saturation=0.72:contrast=1.04:brightness=-0.02",
    "suspense": "colorbalance=rs=-0.06:gs=0.03:bs=0.09:rm=-0.03,eq=saturation=0.68:contrast=1.16:brightness=-0.05",
    "epic": "colorbalance=rs=-0.08:bs=0.09:rh=0.1:gh=0.02:bh=-0.09,eq=contrast=1.18:saturation=1.12",
    "warm": "colorbalance=rm=0.05:bm=-0.04:rh=0.04:bh=-0.03,eq=saturation=1.22:brightness=0.02",
    "punchy": "eq=contrast=1.2:saturation=1.28,colorbalance=rs=-0.03:bs=0.04:rh=0.04:bh=-0.03",
    "chill": "colorbalance=rm=0.04:bm=-0.02,curves=all='0/0.05 1/0.97',eq=saturation=0.92",
}
MOOD_LOOK = {"sad": "sad", "suspense": "suspense", "epic": "epic", "funny": "warm",
             "hype": "punchy", "phonk": "punchy", "chill": "chill"}


def look_for_mood(look: str, mood: str | None) -> str:
    """Resolve a style's look: "auto" follows the clip's music mood (cinema when it has none)."""
    if look != "auto":
        return look
    return MOOD_LOOK.get(mood or "", "cinema")


def brightness(src: pathlib.Path, start: float, span: float, n: int = 5) -> float | None:
    """Average luma (0..255) of a few frames of the clip, or None if it can't be read."""
    import numpy as np
    vals = []
    for k in range(n):
        t = start + span * (k + 0.5) / n
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{t:.3f}", "-i", str(src),
                            "-frames:v", "1", "-vf", "scale=48:48,format=gray", "-f", "rawvideo", "-"],
                           capture_output=True)
        if r.returncode == 0 and r.stdout:
            vals.append(float(np.frombuffer(r.stdout, np.uint8).mean()))
    return sum(vals) / len(vals) if vals else None


def exposure_fix(luma: float | None) -> str:
    """Lift dark footage (night IRL streams) so viewers can see what's happening."""
    if luma is None or luma >= 52:
        return ""
    gamma = min(1.85, (80.0 / max(luma, 18)) ** 0.6)
    return f"eq=gamma={gamma:.2f}:contrast=1.06:saturation=1.1"


def _env(t0: float, rise: float, hold: float, fall: float) -> str:
    """ffmpeg expression: 0 -> 1 eased in over `rise`, held, eased out over `fall`."""
    up = f"clip((t-{t0:.3f})/{rise:.3f}\\,0\\,1)"
    down = f"clip(({t0 + rise + hold + fall:.3f}-t)/{fall:.3f}\\,0\\,1)"
    return f"{up}*{up}*(3-2*{up})*{down}"           # smoothstep in, linear out


def motion_fx(style: Style, punch_times: list[float], boom_time: float | None,
              dur: float, W: int, H: int, pulses: list[float] | None = None,
              flashes: list[float] | None = None, tail_at: float | None = None,
              transitions: list[tuple[float, str]] | None = None,
              holds: list[tuple[float, float, float]] | None = None) -> str:
    """One cheap per-frame pass for the "edited" look (no extra decode, one scale):
    slow push-in over the clip, eased punch-in zooms on the peaks, a shake + white flash on
    the impact moment, then a colour grade (contrast, saturation, sharpen).
    Beat edits add `pulses` (a small zoom kick on each beat), `flashes` (a quick white
    flash on each cut) and `tail_at` (from there on: the high-contrast black & white
    "sigma" look). `transitions` [(t, kind)] mark story cuts: "glitch" (RGB split, noise,
    white scan bars), "whip" (zoom kick + motion blur) or "leak" (green light-leak flash).
    `holds` [(t0, t1, zoom)] keep the frame zoomed in over a span (impact freeze, replay).
    Returns an ffmpeg filter chain (no labels), or "" when every effect is off."""
    parts = []
    zoom = []
    if style.push_in > 0:
        zoom.append(f"{style.push_in:.3f}*t/{max(dur, 0.1):.3f}")
    if style.zoom_punch:
        zoom += [f"0.12*{_env(t, 0.08, 0.35, 0.2)}" for t in punch_times]
    zoom += [f"0.045*clip(1-(t-{t:.3f})/0.22\\,0\\,1)*gte(t\\,{t:.3f})" for t in (pulses or [])]
    trans = transitions or []
    for t0, t1, z in holds or []:
        ramp = min(0.12, (t1 - t0) / 3)
        zoom.append(f"{z:.3f}*clip((t-{t0:.3f})/{ramp:.3f}\\,0\\,1)*clip(({t1:.3f}-t)/{ramp:.3f}\\,0\\,1)")
    zoom += [f"0.16*clip(1-abs(t-{t:.3f})/0.14\\,0\\,1)" for t, k in trans if k == "whip"]
    shake = style.shake and boom_time is not None
    if shake and not zoom:
        zoom.append("0.04")                       # need a little room to shake inside
    if zoom:
        z = "+".join(zoom)
        sx = sy = ""
        if shake:
            w = f"between(t\\,{boom_time:.3f}\\,{boom_time + 0.35:.3f})"
            fade = f"(1-(t-{boom_time:.3f})/0.35)"
            sx = f"+{W * 0.012:.1f}*sin(t*95)*{fade}*{w}"
            sy = f"+{H * 0.008:.1f}*cos(t*83)*{fade}*{w}"
        parts.append(f"scale=w='trunc({W}*(1+{z})/2)*2':h=-2:eval=frame:flags=bicubic")
        parts.append(f"crop={W}:{H}:x='(iw-{W})/2{sx}':y='(ih-{H})/2{sy}'")
    g = max(0.0, min(1.0, style.grade))
    flash = style.flash and boom_time is not None
    if g > 0 or flash:
        eq = []
        if g > 0:
            eq.append(f"contrast={1 + 0.08 * g:.3f}:saturation={1 + 0.22 * g:.3f}")
        if flash:
            eq.append(f"brightness='0.45*clip(1-(t-{boom_time:.3f})/0.14\\,0\\,1)"
                      f"*between(t\\,{boom_time:.3f}\\,{boom_time + 0.14:.3f})':eval=frame")
        parts.append("eq=" + ":".join(eq))
    for t, k in trans:
        on = f"enable='between(t\\,{t - 0.04:.3f}\\,{t + 0.12:.3f})'"
        if k == "glitch":
            parts.append(f"rgbashift=rh=-16:bh=16:rv=4:{on}")
            parts.append(f"noise=alls=38:allf=t:{on}")
            for y, h in ((0.21, 10), (0.27, 4), (0.71, 14)):
                parts.append(f"drawbox=x=0:y={int(H * y)}:w={W}:h={h}:color=white@0.85:t=fill:"
                             f"enable='between(t\\,{t - 0.02:.3f}\\,{t + 0.08:.3f})'")
        elif k == "whip":
            parts.append(f"gblur=sigma=22:sigmaV=1:enable='between(t\\,{t - 0.07:.3f}\\,{t + 0.09:.3f})'")
        elif k == "leak":
            env = f"clip(1-abs(t-{t + 0.03:.3f})/0.16\\,0\\,1)"
            parts.append(f"eq=gamma_g='1+0.9*{env}':gamma_r='1-0.25*{env}':"
                         f"brightness='0.12*{env}':eval=frame:"
                         f"enable='between(t\\,{t - 0.14:.3f}\\,{t + 0.2:.3f})'")
    if flashes:
        fl = "+".join(f"clip(1-(t-{t:.3f})/0.08\\,0\\,1)*gte(t\\,{t:.3f})" for t in flashes)
        parts.append(f"eq=brightness='0.28*min(1\\,{fl})':eval=frame")
    if tail_at is not None:
        parts.append(f"eq=saturation=0.08:contrast=1.35:brightness=-0.04:enable='gte(t\\,{tail_at:.3f})'")
    if style.look in LOOKS:
        parts.append(LOOKS[style.look])
    if g > 0:
        parts.append(f"unsharp=5:5:{0.6 * g:.2f}")
    if style.grain > 0:
        parts.append(f"noise=c0s={int(4 + 10 * min(1.0, style.grain))}:c0f=t")
    if style.vignette:
        parts.append("vignette=angle=PI/5")
    if style.fade_out > 0 and dur > style.fade_out * 2:
        parts.append(f"fade=t=out:st={dur - style.fade_out:.3f}:d={style.fade_out:.3f}")
    return ",".join(parts)


def remap_crop(plan: Plan, segs: list[tuple]) -> Plan:
    """A tracking crop is planned in clip time; after jump cuts / reordering / slow-mo the
    output timeline differs, so map each crop segment onto the output timeline."""
    if plan.layout != "crop" or not plan.crop_segments or not segs:
        return plan
    def x_at(t):
        for a, b, x in plan.crop_segments:
            if t < b:
                return x
        return plan.crop_segments[-1][2]
    out, o = [], 0.0
    for g in segs:
        a, b = g[0], g[1]
        sp = g[2] if len(g) > 2 else 1.0
        od = (b - a) / sp if sp else (b - a)
        if sp == 0:
            out.append((o, o + od, x_at(a)))
        else:
            for ca, cb, x in plan.crop_segments:
                lo, hi = max(a, ca), min(b, cb)
                if hi > lo:
                    out.append((o + (lo - a) / sp, o + (hi - a) / sp, x))
        o += od
    return dataclasses.replace(plan, crop_segments=out or plan.crop_segments)


def output_fps(style: Style, src: pathlib.Path) -> int:
    """30 fps, or the style's higher rate (60 for gameplay) when the source really has it -
    upsampling 30 fps footage to 60 only doubles the encoding work."""
    want = style.fps or config.OUT_FPS
    if want <= config.OUT_FPS:
        return want
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=avg_frame_rate", "-of", "csv=p=0", str(src)],
                         capture_output=True, text=True).stdout.strip()
    try:
        n, _, d = out.partition("/")
        src_fps = float(n) / float(d or 1)
    except (ValueError, ZeroDivisionError):
        src_fps = 0
    return want if src_fps >= want * 0.8 else config.OUT_FPS


def render_clip(src: pathlib.Path, out: pathlib.Path, start: float, end: float, plan: Plan,
                style: Style, ass_path: pathlib.Path | None, punch_times: list[float],
                boom_time: float | None, keep: list[tuple[float, float]] | None = None,
                overlays: list[dict] | None = None,
                bleeps: list[tuple[float, float]] | None = None,
                music: pathlib.Path | None | str = "auto",
                voiceover: list[dict] | None = None, pulses: list[float] | None = None,
                flashes: list[float] | None = None, tail_at: float | None = None,
                transitions: list[tuple[float, str]] | None = None,
                holds: list[tuple[float, float, float]] | None = None,
                sfx_events: list[tuple[float, str]] | None = None,
                music_cues: list[dict] | None = None,
                marks: list[dict] | None = None) -> pathlib.Path:
    """start/end are times in `src`. `keep` are clip-relative ranges to keep, in output order:
    (a, b) or (a, b, speed) - speed 0.5 is slow motion, speed 0 freezes frame a for b - a s;
    punch/boom/overlay/bleep times are in OUTPUT time (after jump cuts). `music` is the bed
    to use: a path, None for no music, or "auto" for the style's mood (deterministic).
    `voiceover`: [{"wav": path, "at": output seconds, "dur": seconds}]; the clip audio and
    music are ducked by style.vo_duck_db while it speaks. `music_cues`: short music
    stings [{"path", "at", "dur", "db"}] (output seconds) that play on part of the clip
    only, e.g. goofy music after a funny moment (see humor.py). `marks`: overlays like
    `overlays`, but drawn into the picture before the zooms and shake, so a circle around
    something stays on it while the frame punches in (annotate.py)."""
    W, H, FPS = config.OUT_W, config.OUT_H, output_fps(style, src)
    span = end - start
    segs = [(max(0.0, k[0]), min(span, k[1]) if (len(k) < 3 or k[2]) else k[1],
             float(k[2]) if len(k) > 2 else 1.0) for k in (keep or [])]
    segs = [g for g in segs if g[1] - g[0] > 0.02]
    seg_out = [(b - a) / sp if sp else (b - a) for a, b, sp in segs]
    simple = all(sp == 1.0 for _, _, sp in segs) and all(
        b[0] >= a[1] - 1e-3 for a, b in zip(segs, segs[1:]))
    if simple and segs and span - sum(seg_out) > 20:
        simple = False      # far-apart story moments: seek to each instead of decoding the gaps
    dur = sum(seg_out) if len(segs) > 1 or (segs and not simple) else span
    sfx = ensure_sfx()
    has_audio = _has_audio(src)
    use_audio = has_audio and not style.mute_source
    fc: list[str] = []
    inputs: list[str] = []

    if segs and not simple:
        # Reordered / slow-mo / freeze shots (hook-first cold open, beat edits): each shot is
        # its own seeked input, so only the frames that are used get decoded and nothing has
        # to be buffered while an earlier shot plays. Speed 0 = freeze frame for (b - a) s.
        cat = ""
        for i, ((a, b, sp), od) in enumerate(zip(segs, seg_out)):
            ln = 0.25 if sp == 0 else b - a
            inputs += ["-ss", f"{start + a:.3f}", "-t", f"{ln + 0.1:.3f}", "-i", str(src)]
            if sp == 0:
                v = (f"[{i}:v]fps={FPS},trim=end_frame=1,setpts=PTS-STARTPTS,"
                     f"tpad=stop_mode=clone:stop_duration={od:.3f}")
            else:
                v = (f"[{i}:v]fps={FPS},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={ln:.3f},"
                     f"trim=duration={ln:.3f},setpts=(PTS-STARTPTS)/{sp:g}")
            fc.append(f"{v},fps={FPS},trim=duration={od:.3f},setsar=1[vk{i}]")
            cat += f"[vk{i}]"
            if use_audio:
                if sp == 0:
                    fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{od:.3f}[ak{i}]")
                else:
                    tempo = ""
                    if sp != 1.0:
                        r, chain = sp, []
                        while r < 0.5:
                            chain.append("atempo=0.5"); r /= 0.5
                        tempo = "," + ",".join(chain + [f"atempo={r:.4f}"])
                    fc.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,"
                              f"apad,atrim=0:{ln:.3f},asetpts=PTS-STARTPTS{tempo},"
                              f"atrim=0:{od:.3f}[ak{i}]")
                cat += f"[ak{i}]"
        n = len(segs)
        fc.append(f"{cat}concat=n={n}:v=1:a={1 if use_audio else 0}"
                  + ("[vcut][acut]" if use_audio else "[vcut]"))
        vsrc, asrc, idx = "vcut", "acut", n
    else:
        inputs = ["-ss", f"{start:.3f}", "-t", f"{span:.3f}", "-i", str(src)]
        # Never black: if the source's video track ends early, hold its last frame.
        fc.append(f"[0:v]tpad=stop_mode=clone:stop_duration={span:.3f}[v0]")
        vsrc, asrc, idx = "v0", "0:a", 1
        keep2 = [(a, b) for a, b, _ in segs]
        if len(keep2) > 1:                      # jump cuts: drop the silent pauses
            sel = _between(keep2)
            fc.append(f"[v0]fps={FPS},select='{sel}',setpts=N/({FPS}*TB)[vcut]")
            vsrc = "vcut"
            if use_audio:
                fc.append(f"[0:a]aselect='{sel}',asetpts=N/SR/TB[acut]")
                asrc = "acut"
    if len(segs) > 1 or (segs and not simple):
        plan = remap_crop(plan, segs)
    fc.append(_video_chain(plan, W, H, vsrc))
    cur = "base"
    lift = exposure_fix(brightness(src, start, span)) if style.auto_exposure else ""
    if lift:
        fc.append(f"[{cur}]{lift}[lit]")
        cur = "lit"

    for k, mk in enumerate(marks or []):
        inputs += ["-loop", "1", "-t", f"{dur:.3f}", "-i", mk["png"]]
        fc.append(f"[{idx}:v]scale={mk['size']}:{mk['size']},format=rgba[mk{k}];"
                  f"[{cur}][mk{k}]overlay={mk['x']}:{mk['y']}:"
                  f"enable='between(t\\,{mk['start']:.3f}\\,{mk['end']:.3f})'[mkd{k}]")
        cur = f"mkd{k}"
        idx += 1

    fx = motion_fx(style, punch_times, boom_time, dur, W, H, pulses, flashes, tail_at, transitions,
                   holds)
    if fx:
        fc.append(f"[{cur}]{fx}[fx]")
        cur = "fx"

    if ass_path is not None:
        fc.append(f"[{cur}]subtitles=filename={_fesc(str(ass_path))}"
                  f":fontsdir={_fesc(str(config.FONTS_DIR))}[subbed]")
        cur = "subbed"

    for k, ov in enumerate(overlays or []):
        inputs += ["-loop", "1", "-t", f"{dur:.3f}", "-i", ov["png"]]
        fc.append(f"[{idx}:v]scale={ov['size']}:{ov['size']},format=rgba[em{k}];"
                  f"[{cur}][em{k}]overlay={ov['x']}:{ov['y']}:"
                  f"enable='between(t\\,{ov['start']:.3f}\\,{ov['end']:.3f})'[ov{k}]")
        cur = f"ov{k}"
        idx += 1

    if style.progress_bar:
        fc.append(f"color=c=0x{style.bar_color}:s={W}x10:r={FPS}:d={dur:.3f}[bar];"
                  f"[{cur}][bar]overlay=x='-w+w*t/{dur:.3f}':y={H - 10}:shortest=1[barred]")
        cur = "barred"
    fc.append(f"[{cur}]fps={FPS},format=yuv420p[vout]")

    # ---- audio ----
    mix = []
    if music == "auto":
        music = pick_music(style.music_mood)
    vo = [v for v in (voiceover or []) if v["at"] < dur]
    cues = [q for q in (music_cues or []) if q.get("path") and q["at"] < dur - 1.0]
    duck = ""
    if vo:
        k = 10 ** (style.vo_duck_db / 20)
        duck = (f",volume='if({_between([(v['at'] - 0.1, v['at'] + v['dur'] + 0.1) for v in vo])}"
                f"\\,{k:.3f}\\,1)':eval=frame")
    if use_audio:
        mute = f",volume='if({_between(bleeps)}\\,0\\,1)':eval=frame" if bleeps else ""
        fc.append(f"[{asrc}]aresample=48000,highpass=f=70,"
                  f"acompressor=threshold=0.125:ratio=3:attack=10:release=200{mute}{duck}[voice0]")
        n_sc = (1 if music else 0) + len(cues)
        fc.append(f"[voice0]asplit={n_sc + 1}[voice]" + "".join(f"[sc{k}]" for k in range(n_sc))
                  if n_sc else "[voice0]anull[voice]")
        mix.append("[voice]")
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        chain = (f"[{idx}:a]aresample=48000,atrim=0:{dur:.3f},volume={style.music_db}dB,"
                 f"afade=t=in:d=0.4,afade=t=out:st={max(dur - 1.2, 0):.3f}:d=1.2{duck}")
        if use_audio:
            fc.append(chain + "[mraw]")
            fc.append("[mraw][sc0]sidechaincompress=threshold=0.03:ratio=6:attack=30:release=400[mus]")
        else:
            fc.append(chain + "[mus]")
        mix.append("[mus]")
        idx += 1
    for k, q in enumerate(cues):
        ln = min(q["dur"], dur - q["at"])
        ms = int(q["at"] * 1000)
        inputs += ["-stream_loop", "-1", "-i", str(q["path"])]
        chain = (f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{ln:.3f},"
                 f"afade=t=in:d=0.12,afade=t=out:st={max(ln - 0.7, 0):.3f}:d=0.7,"
                 f"volume={q['db']}dB{duck},adelay={ms}|{ms}")
        if use_audio:
            sc = f"[sc{k + (1 if music else 0)}]"
            fc.append(chain + f"[craw{k}]")
            fc.append(f"[craw{k}]{sc}sidechaincompress=threshold=0.05:ratio=3:attack=30:release=300[cue{k}]")
        else:
            fc.append(chain + f"[cue{k}]")
        mix.append(f"[cue{k}]"); idx += 1
    if bleeps and use_audio:
        inputs += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "sine=frequency=1000:sample_rate=48000"]
        fc.append(f"[{idx}:a]volume='if({_between(bleeps)}\\,0.35\\,0)':eval=frame[bleep]")
        mix.append("[bleep]"); idx += 1
    for k, v in enumerate(vo):
        ms = int(v["at"] * 1000)
        inputs += ["-i", str(v["wav"])]
        fc.append(f"[{idx}:a]aresample=48000,highpass=f=90,"
                  f"acompressor=threshold=0.1:ratio=3:attack=5:release=120,volume=3dB,"
                  f"adelay=delays={ms}:all=1[vo{k}]")
        mix.append(f"[vo{k}]"); idx += 1
    if style.sfx_whoosh:
        inputs += ["-i", sfx["whoosh"]]
        fc.append(f"[{idx}:a]aresample=48000,volume=-9dB[wh]")
        mix.append("[wh]"); idx += 1
    if style.sfx_boom and boom_time is not None and 0.3 < boom_time < dur - 0.3:
        ms = int(boom_time * 1000)
        inputs += ["-i", sfx["boom"]]
        fc.append(f"[{idx}:a]aresample=48000,volume=-6dB,adelay={ms}|{ms}[bm]")
        mix.append("[bm]"); idx += 1

    for k, (t, name) in enumerate(sfx_events or []):
        if name not in sfx or not 0 <= t < dur - 0.1:
            continue
        ms = int(t * 1000)
        inputs += ["-i", sfx[name]]
        fc.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume=-8dB,"
                  f"adelay={ms}|{ms}[sx{k}]")
        mix.append(f"[sx{k}]"); idx += 1

    if mix:
        if len(mix) == 1:
            fc.append(f"{mix[0]}apad,atrim=0:{dur:.3f}[amix]")
        else:
            # Pad every input to the full length first: ffmpeg's amix can end the mix early
            # when a short input (a voiceover line) meets a concatenated stream.
            padded = []
            for i, m in enumerate(mix):
                fc.append(f"{m}apad=whole_dur={dur:.3f}[mp{i}]")
                padded.append(f"[mp{i}]")
            fc.append(f"{''.join(padded)}amix=inputs={len(mix)}:normalize=0:duration=longest,"
                      f"atrim=0:{dur:.3f}[amix]")
        fade = (f",afade=t=out:st={dur - style.fade_out:.3f}:d={style.fade_out:.3f}"
                if style.fade_out > 0 and dur > style.fade_out * 2 else "")
        fc.append("[amix]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
                  f"aformat=channel_layouts=stereo{fade}[aout]")

    cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error", *inputs,
           "-filter_complex", ";".join(fc), "-map", "[vout]"]
    if mix:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high",
            "-r", str(FPS), "-t", f"{dur:.3f}", "-movflags", "+faststart", str(out)]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError("ffmpeg failed:\n" + res.stderr[-3000:])
    return out


def thumbnail(video: pathlib.Path, t: float, out: pathlib.Path) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{max(t, 0):.2f}",
                    "-i", str(video), "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "4",
                    str(out)], capture_output=True)


def _has_audio(path: pathlib.Path) -> bool:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                          "stream=index", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    return bool(out.strip())
