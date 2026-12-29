#!/usr/bin/env python3
import json
import os
import sys
import datetime
import subprocess
import shutil
import urllib.request
import urllib.parse
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from llm_helper import ask_llm

try:
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
    from english_cli.paths import cache_dir
    from english_cli.services import submit_review as submit_review_service
    from english_cli.sm2 import update_sm2 as shared_update_sm2
    from english_cli.storage import Database
    CACHE_DIR = str(cache_dir())
except ImportError:
    submit_review_service = None
    shared_update_sm2 = None
    Database = None
    CACHE_DIR = os.path.expanduser("~/.cache/dict")

# ANSI Color Codes
BOLD = "\033[1m"
BLUE = "\033[94m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
RESET = "\033[0m"

# File Paths
DICT_CACHE = os.path.join(CACHE_DIR, "dict_cache.json")
SRS_CACHE = os.path.join(CACHE_DIR, "srs_cache.json")

def load_json(filepath):
    if Database is not None:
        store = Database(legacy_cache=CACHE_DIR)
        if os.path.basename(filepath) == "dict_cache.json":
            return store.get_all_words()
        if os.path.basename(filepath) == "srs_cache.json":
            return store.get_srs_cache()
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError:
            return {}
    return {}

def save_json(filepath, data):
    if Database is not None:
        store = Database(legacy_cache=CACHE_DIR)
        if os.path.basename(filepath) == "srs_cache.json":
            store.save_srs_cache(data)
            return
        if os.path.basename(filepath) == "dict_cache.json":
            for word, entry in data.items():
                store.save_word(
                    word,
                    entry.get("definitions", []),
                    entry.get("examples"),
                )
            return
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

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

def get_due_words(dict_data, srs_data):
    today = datetime.date.today().isoformat()
    due_words = []
    for word in dict_data.keys():
        if word not in srs_data:
            srs_data[word] = {
                "reps": 0,
                "interval": 0,
                "ease": 2.5,
                "next_review": today
            }
        if srs_data[word]["next_review"] <= today:
            due_words.append(word)
    return due_words

def update_sm2(choice, reps, interval, ease):
    if shared_update_sm2 is not None:
        return shared_update_sm2(choice, reps, interval, ease)
    if choice == 1:
        reps = 0
        interval = 1
        ease = max(1.3, ease - 0.2)
    elif choice == 2:
        interval = 1 if reps == 0 else max(1, int(interval * 1.2))
        ease = max(1.3, ease - 0.15)
        reps += 1
    elif choice == 3:
        if reps == 0:
            interval = 3
        elif reps == 1:
            interval = 6
        else:
            interval = int(interval * ease)
        reps += 1
    elif choice == 4:
        if reps == 0:
            interval = 7
        elif reps == 1:
            interval = 10
        else:
            interval = int(interval * ease * 1.3)
        ease += 0.15
        reps += 1
    return reps, interval, ease

def show_stats():
    dict_data = load_json(DICT_CACHE)
    srs_data = load_json(SRS_CACHE)
    today = datetime.date.today().isoformat()

    total_words = len(dict_data)
    reviewed = 0
    due_today = 0
    mastered = 0  # interval >= 7 days
    learning = 0  # interval < 7 days

    upcoming = {}
    for word in dict_data.keys():
        stats = srs_data.get(word)
        if not stats or stats.get("reps", 0) == 0:
            due_today += 1
            continue

        reviewed += 1
        next_rev = stats.get("next_review", today)
        if next_rev <= today:
            due_today += 1
        else:
            upcoming[next_rev] = upcoming.get(next_rev, 0) + 1

        if stats.get("interval", 0) >= 7:
            mastered += 1
        else:
            learning += 1

    print(f"\n{BOLD}{CYAN}📊 SRS Statistics{RESET}")
    print("--------------------------------------------------")
    print(f"  {BOLD}Total words in cache:{RESET} {total_words}")
    print(f"  {BOLD}Due today:{RESET}            {YELLOW}{due_today}{RESET}")
    print(f"  {BOLD}Learning (<7d):{RESET}       {BLUE}{learning}{RESET}")
    print(f"  {BOLD}Mastered (7d+):{RESET}       {GREEN}{mastered}{RESET}")

    if upcoming:
        print(f"\n{BOLD}Upcoming reviews:{RESET}")
        for date_str in sorted(upcoming.keys())[:5]:
            print(f"  {date_str}: {upcoming[date_str]} word(s)")
    print()

def run_review():
    dict_data = load_json(DICT_CACHE)
    if not dict_data:
        print(f"\n{YELLOW}Your dictionary cache is empty! Look up some words with dict first.{RESET}\n")
        return

    srs_data = load_json(SRS_CACHE)
    due_words = get_due_words(dict_data, srs_data)

    if not due_words:
        print(f"\n{GREEN}🎉 No words due for review today. Great job!{RESET}\n")
        save_json(SRS_CACHE, srs_data)
        return

    print(f"\n{BOLD}{CYAN}📚 You have {len(due_words)} word(s) due for review today.{RESET}\n")

    for idx, word in enumerate(due_words, 1):
        print("--------------------------------------------------")
        print(f" Card {idx}/{len(due_words)} | {BOLD}{BLUE}Word:{RESET} {BOLD}{word.capitalize()}{RESET}")

        try:
            guess = input(f"\nWrite its meaning for AI feedback (or press {BOLD}[Enter]{RESET} to reveal): ").strip()
        except KeyboardInterrupt:
            print(f"\n{YELLOW}Review session paused. Progress saved.{RESET}\n")
            save_json(SRS_CACHE, srs_data)
            return

        speak_text(word)

        entry = dict_data[word]
        if guess:
            ref_defs = "; ".join(d.get("definition", "") for d in entry.get("definitions", [])[:3])
            eval_prompt = (
                f"Word: '{word}'. Reference definitions: {ref_defs}. "
                f"User's guess: '{guess}'. "
                "In 1-2 short sentences, grade if the guess is Correct, Close, or Wrong, and clarify briefly."
            )
            feedback = ask_llm(eval_prompt, system="You are a strict, encouraging English coach.")
            if feedback:
                print(f"\n{CYAN}AI Feedback:{RESET} {feedback}")

        print("\n" + BOLD + "Definitions:" + RESET)
        for d_idx, d in enumerate(entry.get("definitions", []), 1):
            pos_clean = d.get("pos", "")
            pos = f"{GREEN}[{pos_clean}]{RESET} " if pos_clean else ""
            print(f"  {YELLOW}{d_idx}.{RESET} {pos}{d.get('definition', '')}")

        if entry.get("examples"):
            print(f"\n{BOLD}{CYAN}Examples:{RESET}\n{entry['examples']}")

        print(f"\n{BOLD}Rating:{RESET}")
        print(f"  {YELLOW}[1]{RESET} Again (Forgot)               -> 1 day")
        print(f"  {YELLOW}[2]{RESET} Hard  (Remembered w/ effort) -> 1 day")
        print(f"  {YELLOW}[3]{RESET} Good  (Remembered easily)    -> 3 days")
        print(f"  {YELLOW}[4]{RESET} Easy  (Too easy)             -> 7 days")

        while True:
            try:
                choice = input("\nHow well did you know this word? (1-4): ").strip()
                if choice in ["1", "2", "3", "4"]:
                    break
                print(f"{YELLOW}Please enter 1, 2, 3, or 4.{RESET}")
            except KeyboardInterrupt:
                print(f"\n{YELLOW}Review session paused. Progress saved.{RESET}\n")
                save_json(SRS_CACHE, srs_data)
                return

        stats = srs_data[word]
        if submit_review_service is not None:
            state = submit_review_service(
                word,
                int(choice),
                database=Database(legacy_cache=CACHE_DIR),
            )
            reps = state["repetitions"]
            interval = state["interval"]
            ease = state["ease_factor"]
            next_date = datetime.date.fromisoformat(state["due_date"])
        else:
            reps, interval, ease = update_sm2(
                int(choice), stats["reps"], stats["interval"], stats["ease"]
            )
            next_date = datetime.date.today() + datetime.timedelta(days=interval)
        srs_data[word].update({
            "reps": reps,
            "interval": interval,
            "ease": ease,
            "next_review": next_date.isoformat()
        })
        print(f"{GREEN}✓ Next review in {interval} day(s) ({next_date.isoformat()}){RESET}\n")

    save_json(SRS_CACHE, srs_data)
    print(f"{BOLD}{GREEN}✅ Review session completed!{RESET}\n")



if __name__ == "__main__":
    if "-s" in sys.argv or "--stats" in sys.argv:
        show_stats()
    else:
        run_review()
