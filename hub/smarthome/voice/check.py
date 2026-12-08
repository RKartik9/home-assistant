"""Voice setup helper.

  python -m smarthome.voice.check --list         list microphones / speakers
  python -m smarthome.voice.check --wake         show live wake word scores
  python -m smarthome.voice.check --transcribe   record one command, show text + parsed intent
"""
from __future__ import annotations

import argparse
import logging
import time

from smarthome.config import load_devices, load_settings, resolve_path
from smarthome.devices import Registry


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--list", action="store_true")
    p.add_argument("--wake", action="store_true")
    p.add_argument("--transcribe", action="store_true")
    p.add_argument("--say", metavar="TEXT")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    s = load_settings().voice

    if args.list:
        import sounddevice as sd
        print(sd.query_devices())
        print("\nSet voice.input_device in config/settings.yaml to a name or number above.")

    if args.say:
        from smarthome.voice.tts import Speaker
        Speaker(True, resolve_path(s.tts.voice_model),
                resolve_path(s.tts.voice_model_hi) if s.tts.voice_model_hi else None).say(
            args.say, "hi" if any("\u0900" <= c <= "\u097f" for c in args.say) else "en")

    if args.wake:
        from smarthome.voice.audio import MicStream
        from smarthome.voice.wakeword import WakeWord
        ww = WakeWord(s.wake_word, s.wake_threshold)
        mic = MicStream(s.input_device)
        mic.start()
        print(f"Say '{s.wake_word.replace('_', ' ')}'. Ctrl+C to stop.")
        try:
            while True:
                chunk = mic.read()
                if chunk is None:
                    continue
                score = ww.score(chunk)
                bar = "#" * int(score * 40)
                print(f"\r{score:5.2f} {bar:<40}", end="", flush=True)
                if score >= s.wake_threshold:
                    print("  <-- DETECTED")
                    time.sleep(1)
                    mic.clear()
                    ww.reset()
        except KeyboardInterrupt:
            print()
        finally:
            mic.stop()

    if args.transcribe:
        from smarthome.intent import parse
        from smarthome.voice.audio import MicStream
        from smarthome.voice.stt import Transcriber
        from smarthome.voice.vad import CommandRecorder
        registry = Registry.from_config(load_devices())
        stt = Transcriber(s.stt_model, s.stt_device, s.stt_compute_type, s.language,
                          [d.name for d in registry.all()])
        mic = MicStream(s.input_device)
        mic.start()
        print("Speak a command now...")
        audio = CommandRecorder().record(mic, s.max_command_seconds, s.end_silence_ms)
        mic.stop()
        if audio is None:
            print("No speech detected.")
            return
        t0 = time.monotonic()
        text, lang = stt.transcribe(audio)
        print(f"Heard [{lang}, {time.monotonic() - t0:.1f}s]: {text}")
        result = parse(text, registry)
        print("Parsed:", result.commands if result.ok else result.error)


if __name__ == "__main__":
    main()
