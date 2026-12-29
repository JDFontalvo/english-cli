#!/usr/bin/env python3
import os
import re
import sys
import json
import curses
import shutil
import subprocess
import argparse
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from llm_helper import ask_llm

try:
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
    from english_cli.paths import cache_dir
    from english_cli.filtering import find_candidates
    from english_cli.pdf_adapter import extract_text as extract_pdf_text
    from english_cli.storage import Database
    CACHE_DIR = str(cache_dir())
except ImportError:
    find_candidates = None
    Database = None
    extract_pdf_text = None
    CACHE_DIR = os.path.expanduser("~/.cache/dict")

# ANSI Colors
BOLD = "\033[1m"
BLUE = "\033[94m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
RESET = "\033[0m"

DICT_CACHE = os.path.join(CACHE_DIR, "dict_cache.json")
KNOWN_FILE = os.path.join(CACHE_DIR, "known_words.txt")
GLOSSARY_DIR = os.path.join(CACHE_DIR, "glossaries")

STOPWORDS = {
    "the", "and", "that", "have", "for", "not", "with", "you", "this", "but",
    "his", "from", "they", "say", "her", "she", "will", "one", "all", "would",
    "there", "their", "what", "out", "about", "who", "get", "which", "when",
    "make", "can", "like", "time", "just", "him", "know", "take", "into", "your",
    "good", "some", "could", "them", "see", "other", "than", "then", "now", "look",
    "only", "come", "its", "over", "think", "also", "back", "after", "use", "two",
    "how", "our", "work", "first", "well", "way", "even", "new", "want", "because",
    "any", "these", "give", "day", "most", "was", "were", "been", "are", "had",
    "has", "did", "does", "may", "might", "must", "should", "very", "such", "much",
    "more", "many", "before", "through", "where", "while", "still", "between",
    "being", "both", "under", "again", "here", "each", "own", "same", "those",
    "during", "without", "within", "always", "never", "often", "however", "though",
    "chapter", "page", "figure", "table", "section", "said", "made", "used"
}

def load_json(path):
    if Database is not None and os.path.basename(path) == "dict_cache.json":
        return Database(legacy_cache=CACHE_DIR).get_all_words()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError:
            return {}
    return {}

def load_known():
    if Database is not None:
        return Database(legacy_cache=CACHE_DIR).known_words()
    if not os.path.exists(KNOWN_FILE):
        return set()
    with open(KNOWN_FILE, "r", encoding="utf-8") as f:
        return {line.strip().lower() for line in f if line.strip()}

def save_known(word):
    if Database is not None:
        Database(legacy_cache=CACHE_DIR).mark_known({word})
        return
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(KNOWN_FILE, "a", encoding="utf-8") as f:
        f.write(word.lower().strip() + "\n")

def extract_text(filepath, start_page=None, end_page=None):
    if not os.path.exists(filepath):
        print(f"{YELLOW}File not found: {filepath}{RESET}")
        sys.exit(1)

    ext = os.path.splitext(filepath)[1].lower()
    if ext == ".pdf":
        if extract_pdf_text is not None:
            try:
                return extract_pdf_text(filepath, start_page, end_page)
            except RuntimeError as exc:
                print(f"{YELLOW}{exc}{RESET}")
                sys.exit(1)
        if not shutil.which("pdftotext"):
            print(f"{YELLOW}'pdftotext' not found. Run: sudo apt install poppler-utils{RESET}")
            sys.exit(1)
        cmd = ["pdftotext"]
        if start_page:
            cmd += ["-f", str(start_page)]
        if end_page:
            cmd += ["-l", str(end_page)]
        cmd += [filepath, "-"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print(f"{YELLOW}Error reading PDF: {res.stderr.strip()}{RESET}")
            sys.exit(1)
        return res.stdout
    else:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()

def find_candidate_words(text, limit=None, min_len=3):
    if Database is not None and find_candidates is not None:
        store = Database(legacy_cache=CACHE_DIR)
        return find_candidates(
            text,
            dict_words=store.word_keys(),
            known_words=store.known_words(),
            limit=limit,
            min_len=min_len,
        )
    dict_cache = set(load_json(DICT_CACHE).keys())
    known = load_known()

    raw_tokens = re.findall(r"\b[a-zA-Z]{%d,}\b" % min_len, text)
    lower_counts = Counter()
    upper_counts = Counter()

    for tok in raw_tokens:
        low = tok.lower()
        lower_counts[low] += 1
        if tok[0].isupper():
            upper_counts[low] += 1

    filtered = {}
    for w, count in lower_counts.items():
        if w in STOPWORDS or w in dict_cache or w in known:
            continue
        if upper_counts[w] / count > 0.8:
            continue
        filtered[w] = count

    counter = Counter(filtered)
    return counter.most_common(limit) if limit else counter.most_common()

def build_glossary_llm(words, context_name):
    # En chunks de 30 para no cortar ni saturar tokens en FreeLLMAPI
    chunk_size = 30
    outputs = []
    for i in range(0, len(words), chunk_size):
        chunk = words[i:i + chunk_size]
        word_list = ", ".join(w for w, _ in chunk)
        prompt = (
            f"I am about to read '{context_name}'. "
            f"Create a concise English-only pre-reading glossary for these words: {word_list}.\n"
            "Do NOT include Spanish or any translation. "
            "For each word, use exactly this one-line format:\n"
            "- **word**: brief English definition"
        )
        res = ask_llm(prompt, system="You are a concise English-only reading coach.", timeout=40, max_tokens=1200)
        if res:
            outputs.append(res)
    return "\n".join(outputs) if outputs else None

def add_to_dict(word):
    dict_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dict.py")
    subprocess.run(["python3", dict_script, word, "-e"])

def select_with_mouse(title, items):
    """Interactive scrollable checkbox menu using curses (mouse click + keyboard)."""
    checked = [False] * len(items)

    def _ui(stdscr):
        curses.curs_set(0)
        curses.mousemask(curses.ALL_MOUSE_EVENTS)
        pos = 0
        offset = 0

        while True:
            stdscr.clear()
            max_y, max_x = stdscr.getmaxyx()
            list_start = 3
            visible_rows = max(1, max_y - list_start - 2)

            if pos < offset:
                offset = pos
            elif pos >= offset + visible_rows:
                offset = pos - visible_rows + 1

            stdscr.addstr(0, 0, title[:max_x - 1], curses.A_BOLD)
            help_text = "Clic/Espacio: marcar | a: todas/ninguna | Flechas: mover | Enter: confirmar | q: saltar"
            stdscr.addstr(1, 0, help_text[:max_x - 1])

            for screen_i in range(visible_rows):
                idx = offset + screen_i
                if idx >= len(items):
                    break
                mark = "[x]" if checked[idx] else "[ ]"
                line = f"{mark} {items[idx]}"[:max_x - 3]
                attr = curses.A_REVERSE if idx == pos else curses.A_NORMAL
                stdscr.addstr(list_start + screen_i, 2, line, attr)

            count_sel = sum(checked)
            footer = f"Seleccionadas: {count_sel}/{len(items)}  (Mostrando {offset + 1}-{min(offset + visible_rows, len(items))})"
            stdscr.addstr(max_y - 1, 0, footer[:max_x - 1])

            stdscr.refresh()
            key = stdscr.getch()

            if key in (curses.KEY_UP, ord("k")) and pos > 0:
                pos -= 1
            elif key in (curses.KEY_DOWN, ord("j")) and pos < len(items) - 1:
                pos += 1
            elif key == curses.KEY_PPAGE:
                pos = max(0, pos - visible_rows)
            elif key == curses.KEY_NPAGE:
                pos = min(len(items) - 1, pos + visible_rows)
            elif key == ord(" "):
                checked[pos] = not checked[pos]
            elif key in (ord("a"), ord("A")):
                new_state = not all(checked)
                checked[:] = [new_state] * len(items)
            elif key == curses.KEY_MOUSE:
                try:
                    _, _, my, _, _ = curses.getmouse()
                    idx = offset + (my - list_start)
                    if 0 <= idx < len(items) and list_start <= my < list_start + visible_rows:
                        pos = idx
                        checked[idx] = not checked[idx]
                except curses.error:
                    pass
            elif key in (10, 13):  # Enter
                return [i for i, c in enumerate(checked) if c]
            elif key in (ord("q"), 27):  # q or Esc
                return []

    return curses.wrapper(_ui)

def main():
    parser = argparse.ArgumentParser(
        description="Extract new words from PDF/TXT/MD, build an English-only glossary, and queue flashcards."
    )
    parser.add_argument("file", help="Path to PDF, TXT, or MD file")
    parser.add_argument("-f", "--from-page", type=int, help="Start page (PDF only)")
    parser.add_argument("-l", "--to-page", type=int, help="End page (PDF only)")
    parser.add_argument("-n", "--limit", type=int, default=None, help="Max new words to show (default: all)")
    parser.add_argument("--no-ai", action="store_true", help="Skip FreeLLMAPI glossary generation")
    parser.add_argument("--save", action="store_true", help="Save glossary as Markdown in ~/.cache/dict/glossaries/")
    args = parser.parse_args()

    text = extract_text(args.file, args.from_page, args.to_page)
    if not text.strip():
        print(f"{YELLOW}No readable text found in that file/range.{RESET}")
        return

    candidates = find_candidate_words(text, limit=args.limit)
    if not candidates:
        print(f"{GREEN}No new candidate words found! Everything is already known or cached.{RESET}")
        return

    label = os.path.basename(args.file)
    if args.from_page or args.to_page:
        label += f" (pages {args.from_page or 1}-{args.to_page or 'end'})"

    print(f"\n{BOLD}{CYAN}📖 Pre-reading report: {label} — {len(candidates)} words{RESET}")
    print("--------------------------------------------------")
    for idx, (word, count) in enumerate(candidates, 1):
        print(f"  {YELLOW}{idx:3d}.{RESET} {BOLD}{word}{RESET}  ({count}x)")

    glossary = None
    if not args.no_ai:
        print(f"\n{BLUE}Generating English-only glossary with FreeLLMAPI...{RESET}")
        glossary = build_glossary_llm(candidates, label)
        if glossary:
            print(f"\n{BOLD}{CYAN}Glossary:{RESET}\n{glossary}\n")
        else:
            print(f"{YELLOW}(FreeLLMAPI offline or FLA_KEY not set — continuing with word list){RESET}\n")

    if args.save and glossary:
        os.makedirs(GLOSSARY_DIR, exist_ok=True)
        out_name = re.sub(r"[^a-zA-Z0-9_-]", "_", label) + ".md"
        out_path = os.path.join(GLOSSARY_DIR, out_name)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(f"# Glossary: {label}\n\n{glossary}\n")
        print(f"{GREEN}✓ Saved glossary to {out_path}{RESET}\n")

    input(f"Press {BOLD}[Enter]{RESET} to open the checkbox selector...")

    labels = [f"{w} ({c}x)" for w, c in candidates]

    # 1. Agregar a dict & review
    to_add_idx = select_with_mouse("ADD to dict & review:", labels)
    selected_set = set(to_add_idx)

    for i in to_add_idx:
        add_to_dict(candidates[i][0])

    # 2. Marcar como ya conocidas
    remaining_idx = [i for i in range(len(candidates)) if i not in selected_set]
    if remaining_idx:
        rem_labels = [labels[i] for i in remaining_idx]
        picked = select_with_mouse("Mark as ALREADY KNOWN (hide in future reads):", rem_labels)
        for p in picked:
            word = candidates[remaining_idx[p]][0]
            save_known(word)
            print(f"{GREEN}✓ Marked '{word}' as known.{RESET}")

    print(f"\n{BOLD}{GREEN}✅ Ready to read! Run 'review' to drill the new words first.{RESET}\n")

def main():
    parser = argparse.ArgumentParser(
        description="Extract new words from PDF/TXT/MD, select with mouse, build English-only glossary, and queue flashcards."
    )
    parser.add_argument("file", help="Path to PDF, TXT, or MD file")
    parser.add_argument("-f", "--from-page", type=int, help="Start page (PDF only)")
    parser.add_argument("-l", "--to-page", type=int, help="End page (PDF only)")
    parser.add_argument("-n", "--limit", type=int, default=None, help="Max new words to show (default: all)")
    parser.add_argument("--no-ai", action="store_true", help="Skip FreeLLMAPI glossary generation")
    parser.add_argument("--save", action="store_true", help="Save glossary as Markdown in ~/.cache/dict/glossaries/")
    args = parser.parse_args()

    text = extract_text(args.file, args.from_page, args.to_page)
    if not text.strip():
        print(f"{YELLOW}No readable text found in that file/range.{RESET}")
        return

    candidates = find_candidate_words(text, limit=args.limit)
    if not candidates:
        print(f"{GREEN}No new candidate words found! Everything is already known or cached.{RESET}")
        return

    label = os.path.basename(args.file)
    if args.from_page or args.to_page:
        label += f" (pages {args.from_page or 1}-{args.to_page or 'end'})"

    print(f"\n{BOLD}{CYAN}📖 Pre-reading: {label} — {len(candidates)} candidate words found.{RESET}")
    input(f"Press {BOLD}[Enter]{RESET} to select the ones you DON'T know...")

    labels = [f"{w} ({c}x)" for w, c in candidates]

    # 1. Primero eliges solo las que NO conoces (clic / espacio / Enter)
    to_add_idx = select_with_mouse(f"ADD to dict & glossary ({label}):", labels)
    selected_words = [candidates[i] for i in to_add_idx]
    selected_set = set(to_add_idx)

    # 2. Recién ahora genera el glosario en inglés solo para esas palabras
    glossary = None
    if selected_words and not args.no_ai:
        print(f"\n{BLUE}Generating English-only glossary for {len(selected_words)} selected word(s)...{RESET}")
        glossary = build_glossary_llm(selected_words, label)
        if glossary:
            print(f"\n{BOLD}{CYAN}Glossary:{RESET}\n{glossary}\n")
        else:
            print(f"{YELLOW}(FreeLLMAPI unavailable or timed out — adding to dict without glossary){RESET}\n")

    if args.save and glossary:
        os.makedirs(GLOSSARY_DIR, exist_ok=True)
        out_name = re.sub(r"[^a-zA-Z0-9_-]", "_", label) + ".md"
        out_path = os.path.join(GLOSSARY_DIR, out_name)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(f"# Glossary: {label}\n\n{glossary}\n")
        print(f"{GREEN}✓ Saved glossary to {out_path}{RESET}\n")

    # 3. Agregar las seleccionadas a dict_cache.json (y review)
    for word, _ in selected_words:
        add_to_dict(word)

    # 4. Opcional: marcar el resto como ya conocidas
    remaining_idx = [i for i in range(len(candidates)) if i not in selected_set]
    if remaining_idx:
        print(f"\n{YELLOW}{len(remaining_idx)} word(s) remaining.{RESET}")
        if input("Mark remaining words as ALREADY KNOWN? (y/N): ").strip().lower() == "y":
            for i in remaining_idx:
                save_known(candidates[i][0])
            print(f"{GREEN}✓ Marked {len(remaining_idx)} words as known.{RESET}")

    print(f"\n{BOLD}{GREEN}✅ Ready to read! Run 'review' to drill the new words first.{RESET}\n")

if __name__ == "__main__":
    main()
