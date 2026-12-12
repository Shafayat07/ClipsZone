# Voiceover voices (optional, free, local)

ClipsZone can speak a short original hook / context / payoff over each clip
(`--voiceover auto|kokoro|piper`, or `"voiceover": "kokoro"` in a channel profile).
Model files go in this folder. They are not in the repo (too big); they are ignored by git.

## Kokoro (recommended: natural voice, fast on CPU)

    pip install kokoro-onnx

Download these two files from
https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0 into this folder:

- `kokoro-v1.0.int8.onnx` (88 MB; or `kokoro-v1.0.onnx`, 310 MB)
- `voices-v1.0.bin` (27 MB)

Voices: `am_adam` (default), `am_michael`, `af_heart`, `af_bella`, `bm_george`, ...
Pick one with `--vo-voice af_heart` or `"vo_voice"` in a profile.

## Piper (lighter, more robotic)

    pip install piper-tts

Put a voice model and its config here, e.g. `en_US-ryan-high.onnx` and
`en_US-ryan-high.onnx.json` (from the Piper voices list), or set
`CLIPSZONE_PIPER_MODEL=path/to/voice.onnx`.

Licences: Kokoro weights are Apache-2.0, Piper is MIT (check each voice's model card).
