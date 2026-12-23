#!/usr/bin/env python3
import sys
import os
import json
import tempfile
import subprocess
import shutil
import urllib.request
import urllib.parse
import textwrap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from llm_helper import ask_llm

try:
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
    from english_cli.paths import cache_dir
    CACHE_DIR = str(cache_dir())
except ImportError:
    CACHE_DIR = os.path.expanduser("~/.cache/dict")

# ANSI Color Codes
BOLD = "\033[1m"
BLUE = "\033[94m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
RESET = "\033[0m"

# Cache Configuration
CACHE_FILE = os.path.join(CACHE_DIR, "dict_cache.json")

def ensure_cache_dir():
    os.makedirs(CACHE_DIR, exist_ok=True)

def load_cache():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError:
            return {}
    return {}

def save_cache(cache):
    ensure_cache_dir()
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=4, ensure_ascii=False)

def check_and_pause_audio():
    was_playing = False
    if shutil.which("playerctl"):
        try:
            status = subprocess.check_output(
                ["playerctl", "status"], stderr=subprocess.DEVNULL
            ).decode().strip()
            if "Playing" in status:
                was_playing = True
                subprocess.run(["playerctl", "-a", "pause"], stderr=subprocess.DEVNULL)
        except Exception:
            pass

    for tts_engine in ["mpg123", "spd-say", "espeak"]:
        subprocess.run(["killall", "-q", tts_engine], stderr=subprocess.DEVNULL)

    return was_playing

def resume_audio():
    if shutil.which("playerctl"):
        subprocess.run(["playerctl", "play"], stderr=subprocess.DEVNULL)

def speak_text(text):
    if not text.strip():
        return
    temp_path = None
    try:
        encoded_text = urllib.parse.quote(text)
        url = f"https://translate.google.com/translate_tts?ie=UTF-8&q={encoded_text}&tl=en&client=tw-ob"
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req) as response:
            audio_data = response.read()

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as fp:
            fp.write(audio_data)
            temp_path = fp.name

        if shutil.which("mpg123"):
            subprocess.run(["mpg123", "-q", temp_path], stderr=subprocess.DEVNULL)
        else:
            print(f"{YELLOW}(Audio player 'mpg123' not found. Run: sudo apt install mpg123){RESET}")
    except KeyboardInterrupt:
        raise
    except Exception:
        if shutil.which("spd-say"):
            subprocess.run(["spd-say", text], stderr=subprocess.DEVNULL)
        elif shutil.which("espeak"):
            subprocess.run(["espeak", text], stderr=subprocess.DEVNULL)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)

def fetch_data(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req) as response:
        return json.loads(response.read().decode())

def parse_definitions(raw_defs):
    parsed = []
    for item in raw_defs[:5]:
        parts = item.split("\t", 1)
        pos_clean = parts[0].strip() if len(parts) > 1 else ""
        def_text = parts[1] if len(parts) > 1 else parts[0]
        parsed.append({"pos": pos_clean, "definition": def_text})
    return parsed

def get_definition(word, read_aloud=False, read_meanings=False, show_examples=False):
    clean_word = word.lower().strip()
    cache = load_cache()
    cached_entry = cache.get(clean_word)

    parsed_defs = []
    ai_examples = None

    if cached_entry:
        parsed_defs = cached_entry.get("definitions", [])
        ai_examples = cached_entry.get("examples")
    else:
        encoded_word = urllib.parse.quote(clean_word)
        url = f"https://api.datamuse.com/words?sp={encoded_word}&md=d&max=1"
        try:
            data = fetch_data(url)
            if not data or "defs" not in data[0]:
                fallback_url = f"https://api.datamuse.com/words?ml={encoded_word}&md=d&max=1"
                data = fetch_data(fallback_url)

            if not data or "defs" not in data[0]:
                print(f"\n{YELLOW}Could not find definition for '{word}'. Check the spelling.{RESET}\n")
                return

            parsed_defs = parse_definitions(data[0]["defs"])
            cache[clean_word] = {
                "word": clean_word,
                "definitions": parsed_defs
            }
            save_cache(cache)
        except urllib.error.URLError:
            print(f"\n{YELLOW}Offline mode: Word '{word}' is not in your local cache.{RESET}\n")
            return
        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"\nAn error occurred: {e}\n")
            return

    print(f"\n {BOLD}{BLUE}Word:{RESET} {BOLD}{clean_word.capitalize()}{RESET}\n")
    definitions_to_speak = []

    for idx, item in enumerate(parsed_defs, 1):
        pos_clean = item["pos"]
        pos = f"{GREEN}[{pos_clean}]{RESET} " if pos_clean else ""
        definition = item["definition"]
        print(f"  {YELLOW}{idx}.{RESET} {pos}{definition}")

        if read_meanings:
            pos_map = {"n": "noun", "v": "verb", "adj": "adjective", "adv": "adverb"}
            pos_spoken = f"{pos_map.get(pos_clean, pos_clean)}: " if pos_clean else ""
            definitions_to_speak.append(f"{pos_spoken}{definition}")

    print()

    if show_examples:
        if not ai_examples:
            prompt = (
                f"Word: '{clean_word}'. "
                "Give 2 natural, short everyday English example sentences and a brief Spanish meaning. "
                "Format:\n- <sentence 1>\n- <sentence 2>\nES: <traducción>"
            )
            ai_examples = ask_llm(prompt)
            if ai_examples:
                cache[clean_word]["examples"] = ai_examples
                save_cache(cache)

        if ai_examples:
            print(f" {BOLD}{CYAN}Examples:{RESET}\n{ai_examples}\n")
        else:
            print(f" {YELLOW}(FreeLLMAPI offline o FLA_KEY no configurada){RESET}\n")

    if read_meanings:
        speak_text(clean_word)
        for idx, def_text in enumerate(definitions_to_speak, 1):
            full_str = f"Definition {idx}. {def_text}"
            for chunk in textwrap.wrap(full_str, 190):
                speak_text(chunk)
    elif read_aloud:
        speak_text(clean_word)

if __name__ == "__main__":
    args = sys.argv[1:]
    read_aloud = False
    read_meanings = False
    show_examples = False

    if "-m" in args or "--meanings" in args:
        read_meanings = True
        args = [arg for arg in args if arg not in ("-m", "--meanings")]
    if "-s" in args or "--speak" in args:
        read_aloud = True
        args = [arg for arg in args if arg not in ("-s", "--speak")]
    if "-e" in args or "--example" in args:
        show_examples = True
        args = [arg for arg in args if arg not in ("-e", "--example")]

    if args:
        target_word = " ".join(args)
    else:
        try:
            target_word = input("Enter word to search: ").strip()
        except KeyboardInterrupt:
            print("\n")
            sys.exit(0)

    was_playing = False
    if target_word and (read_aloud or read_meanings):
        was_playing = check_and_pause_audio()

    try:
        if target_word:
            get_definition(target_word, read_aloud=read_aloud, read_meanings=read_meanings, show_examples=show_examples)
    except KeyboardInterrupt:
        print(f"\n{YELLOW}Playback cancelled by user.{RESET}\n")
        for tts in ["mpg123", "spd-say", "espeak"]:
            subprocess.run(["killall", "-q", tts], stderr=subprocess.DEVNULL)
    finally:
        if was_playing:
            resume_audio()
