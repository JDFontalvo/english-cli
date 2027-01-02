"use strict";

const state = {
  backend: null,
  activeView: "home",
  document: null,
  candidates: [],
  candidateIndex: 0,
  cards: [],
  cardIndex: 0,
  revealed: false,
  reviewProcessing: false,
  interactiveDocument: null,
  interactiveSession: null,
  interactiveSessionCounter: 0,
  pendingInteractiveSessionId: null,
  interactiveChunks: new Map(),
  interactiveChunkCacheBytes: 0,
  interactiveChunkHistory: [],
  interactiveChunkHistoryIndex: -1,
  interactiveChunkPrefetches: new Set(),
  pendingInteractiveChunk: null,
  pendingQueueWord: null,
  queueTimer: null,
};

const INTERACTIVE_CHUNK_CACHE_LIMIT = 1024 * 1024;
const DEFAULT_PAGE_BYTES_HINT = 6 * 1024;

const titles = {
  home: "Welcome back",
  reader: "Read & collect",
  dictionary: "Dictionary",
  review: "Review your words",
  statistics: "Your statistics",
  "ai-settings": "AI API settings",
};

function element(id) {
  return document.getElementById(id);
}

function speakWord(word) {
  if (!("speechSynthesis" in window) || !("SpeechSynthesisUtterance" in window)) {
    showStatus("Speech is not available in this system.", true);
    return;
  }
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(word);
  utterance.lang = "en-US";
  utterance.onerror = () => showStatus("The system could not play this pronunciation.", true);
  window.speechSynthesis.speak(utterance);
}

function showStatus(message, isError = false) {
  const status = element("status");
  status.textContent = message;
  status.classList.add("visible");
  status.classList.toggle("error", isError);
  window.clearTimeout(showStatus.timer);
  showStatus.timer = window.setTimeout(() => status.classList.remove("visible"), 6000);
}

function showView(name) {
  state.activeView = name;
  document.querySelectorAll(".view").forEach((view) => {
    view.classList.toggle("active", view.id === name);
  });
  document.querySelectorAll(".nav-item").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === name);
  });
  element("page-title").textContent = titles[name] || titles.home;
  if (name === "statistics") state.backend.loadStats();
  if (name === "ai-settings") state.backend.loadAISettings();
  if (name === "review" && state.cards.length === 0) state.backend.loadDueCards();
}

function createStat(label, value, note) {
  const card = document.createElement("div");
  card.className = "stat-card";
  const caption = document.createElement("span");
  caption.textContent = label;
  const count = document.createElement("strong");
  count.textContent = String(value);
  const detail = document.createElement("small");
  detail.textContent = note;
  card.append(caption, count, detail);
  return card;
}

function renderStats(stats) {
  const statsConfig = [
    ["Words collected", stats.total_words, "In your local dictionary"],
    ["Due today", stats.due_today, "Ready for active recall"],
    ["Learning", stats.learning, "Intervals under 7 days"],
    ["Mastered", stats.mastered, "Intervals of 7 days or more"],
  ];
  ["home-stats", "full-stats"].forEach((id) => {
    const container = element(id);
    container.replaceChildren(...statsConfig.map((item) => createStat(...item)));
  });
  const upcoming = element("upcoming-list");
  const rows = Object.entries(stats.upcoming || {});
  if (rows.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No upcoming reviews yet.";
    upcoming.replaceChildren(empty);
    return;
  }
  upcoming.replaceChildren(...rows.map(([day, count]) => {
    const row = document.createElement("div");
    row.className = "upcoming-row";
    const date = document.createElement("span");
    date.textContent = day;
    const total = document.createElement("strong");
    total.textContent = `${count} word${count === 1 ? "" : "s"}`;
    row.append(date, total);
    return row;
  }));
}

function renderAISettings(settings) {
  state.aiSettings = settings;
  element("ai-provider").replaceChildren(...settings.providers.map((provider) => {
    const option = document.createElement("option");
    option.value = provider.id;
    option.textContent = provider.label;
    return option;
  }));
  element("ai-provider").value = settings.provider;
  element("ai-endpoint").value = settings.saved_endpoint;
  element("ai-model").value = settings.saved_model;
  element("endpoint-source").textContent = settings.endpoint_source === "environment"
    ? `Active override: ${settings.endpoint} (FLA_URL / ENGLISH_CLI_ROUTER_URL).`
    : "Saved in this app's local settings.";
  element("model-source").textContent = settings.model_source === "environment"
    ? `Active override: ${settings.model} (FLA_MODEL).`
    : "Saved in this app's local settings.";

  const keyStatus = settings.api_key;
  const statusText = element("api-key-status");
  const setKey = element("set-api-key");
  const clearKey = element("clear-api-key");
  setKey.disabled = !keyStatus.secure_storage_available || keyStatus.source === "environment";
  clearKey.disabled = keyStatus.source !== "system keyring";
  if (keyStatus.configured) {
    statusText.textContent = `API key available from ${keyStatus.source}.`;
  } else if (keyStatus.error) {
    statusText.textContent = keyStatus.error;
  } else {
    statusText.textContent = "No API key configured.";
  }
  element("keyring-note").textContent = keyStatus.source === "environment"
    ? "FLA_KEY from the environment or .env takes priority. Remove it there to manage the key in this app."
    : "The key is entered in a native password dialog and stored in your system keyring, never in SQLite or the web page.";
}

function renderWord(entry) {
  const result = element("dictionary-result");
  result.replaceChildren();
  const heading = document.createElement("div");
  heading.className = "word-title";
  const word = document.createElement("h3");
  word.textContent = entry.word;
  const label = document.createElement("span");
  label.textContent = "English";
  const speak = document.createElement("button");
  speak.className = "secondary";
  speak.textContent = "Speak";
  speak.addEventListener("click", () => speakWord(entry.word));
  heading.append(word, label, speak);
  const definitions = document.createElement("ol");
  definitions.className = "definition-list";
  (entry.definitions || []).forEach((item) => {
    const line = document.createElement("li");
    if (item.pos) {
      const pos = document.createElement("span");
      pos.className = "pos";
      pos.textContent = `[${item.pos}]`;
      line.append(pos);
    }
    line.append(document.createTextNode(item.definition));
    definitions.append(line);
  });
  result.append(heading, definitions);
  if (entry.examples) {
    const examples = document.createElement("div");
    examples.className = "example-box";
    examples.textContent = entry.examples;
    result.append(examples);
  } else {
    const generate = document.createElement("button");
    generate.className = "text-button";
    generate.textContent = "Generate English examples";
    generate.addEventListener("click", () => {
      showStatus("Generating English examples…");
      state.backend.lookupWord(JSON.stringify({ word: entry.word, include_examples: true }));
    });
    result.append(generate);
  }
}

function selectedBands() {
  return [...document.querySelectorAll("#cefr-bands input:checked")].map((input) => input.value);
}

function cacheInteractiveChunk(payload) {
  const chunk = payload.chunk;
  if (!chunk) return;
  const key = chunk.start_page;
  const size = new TextEncoder().encode(JSON.stringify(payload)).length;
  const previous = state.interactiveChunks.get(key);
  if (previous) state.interactiveChunkCacheBytes -= previous.size;
  state.interactiveChunks.set(key, { payload, size, lastUsed: Date.now() });
  state.interactiveChunkCacheBytes += size;

  while (state.interactiveChunkCacheBytes > INTERACTIVE_CHUNK_CACHE_LIMIT) {
    const activeStart = state.interactiveDocument?.chunk?.start_page;
    const candidates = [...state.interactiveChunks.entries()]
      .filter(([start]) => start !== activeStart)
      .sort((left, right) => left[1].lastUsed - right[1].lastUsed);
    if (!candidates.length) break;
    const [evictedStart, evicted] = candidates[0];
    state.interactiveChunks.delete(evictedStart);
    state.interactiveChunkCacheBytes -= evicted.size;
  }
}

function chunkRequest(startPage, pageBytesHint) {
  const session = state.interactiveSession;
  return {
    path: session.path,
    range_start: session.rangeStart,
    range_end: session.rangeEnd,
    start_page: startPage,
    page_bytes_hint: pageBytesHint || DEFAULT_PAGE_BYTES_HINT,
    session_id: session.id,
  };
}

function prefetchNextInteractiveChunk(payload) {
  const chunk = payload.chunk;
  if (!chunk?.has_next) return;
  const startPage = chunk.end_page + 1;
  if (state.interactiveChunks.has(startPage) || state.interactiveChunkPrefetches.has(startPage)) return;
  state.interactiveChunkPrefetches.add(startPage);
  state.backend.prefetchInteractiveChunk(JSON.stringify(
    chunkRequest(startPage, chunk.average_page_bytes),
  ));
}

function activateInteractiveChunk(payload, addToHistory = true) {
  const chunk = payload.chunk;
  if (chunk) {
    cacheInteractiveChunk(payload);
    if (addToHistory) {
      const currentIndex = state.interactiveChunkHistoryIndex;
      const previousHistoryItem = state.interactiveChunkHistory[currentIndex - 1];
      const nextHistoryItem = state.interactiveChunkHistory[currentIndex + 1];
      if (previousHistoryItem?.start_page === chunk.start_page) {
        state.interactiveChunkHistoryIndex -= 1;
      } else if (nextHistoryItem?.start_page === chunk.start_page) {
        state.interactiveChunkHistoryIndex += 1;
      } else {
        state.interactiveChunkHistory = state.interactiveChunkHistory.slice(0, currentIndex + 1);
        state.interactiveChunkHistory.push({
          start_page: chunk.start_page,
          average_page_bytes: chunk.average_page_bytes,
        });
        state.interactiveChunkHistoryIndex = state.interactiveChunkHistory.length - 1;
      }
    }
  }
  state.interactiveDocument = payload;
  renderInteractiveDocument(payload);
  prefetchNextInteractiveChunk(payload);
}

function requestInteractiveChunk(startPage, pageBytesHint) {
  const cached = state.interactiveChunks.get(startPage);
  if (cached) {
    cached.lastUsed = Date.now();
    activateInteractiveChunk(cached.payload);
    return;
  }
  if (state.interactiveChunkPrefetches.has(startPage)) {
    state.pendingInteractiveChunk = startPage;
    showStatus("Preparing the next pages…");
    return;
  }
  state.pendingInteractiveChunk = startPage;
  showStatus("Loading the next pages…");
  state.backend.loadInteractiveChunk(JSON.stringify(chunkRequest(startPage, pageBytesHint)));
}

function navigateInteractiveChunk(direction) {
  const chunk = state.interactiveDocument?.chunk;
  if (!chunk) return;
  if (direction < 0) {
    if (state.interactiveChunkHistoryIndex <= 0) return;
    const previous = state.interactiveChunkHistory[state.interactiveChunkHistoryIndex - 1];
    requestInteractiveChunk(previous.start_page, previous.average_page_bytes);
  } else if (chunk.has_next) {
    requestInteractiveChunk(chunk.end_page + 1, chunk.average_page_bytes);
  }
}

function renderInteractiveDocument(payload) {
  const container = element("interactive-document");
  container.replaceChildren();
  container.scrollTop = 0;
  container.classList.remove("hidden");
  const bands = selectedBands();
  let currentPage = null;
  (payload.paragraphs || []).forEach((paragraph) => {
    if (paragraph.page_number && paragraph.page_number !== currentPage) {
      currentPage = paragraph.page_number;
      const heading = document.createElement("h4");
      heading.className = "interactive-page-heading";
      heading.textContent = `PAGE ${currentPage}`;
      container.append(heading);
    }
    const block = document.createElement("div");
    block.className = "reading-paragraph";
    block.dataset.paragraph = String(paragraph.number);
    if (paragraph.page_number) block.dataset.page = String(paragraph.page_number);
    const parts = paragraph.text.split(/(\b[A-Za-z][A-Za-z'-]{2,}\b)/g);
    parts.forEach((part) => {
      const details = payload.highlighted[part.toLowerCase()];
      if (!details || !bands.includes(details.cefr)) {
        block.append(document.createTextNode(part));
        return;
      }
      const mark = document.createElement("mark");
      mark.className = "cefr-word";
      mark.dataset.word = details.word;
      mark.dataset.cefr = details.cefr;
      mark.style.setProperty("--cefr-color", payload.palette[details.cefr]);
      mark.textContent = part;
      mark.tabIndex = 0;
      mark.setAttribute("aria-label", `${details.word}, CEFR ${details.cefr}`);
      mark.addEventListener("mouseenter", (event) => showWordPopover(event.currentTarget, details));
      mark.addEventListener("focus", (event) => showWordPopover(event.currentTarget, details));
      mark.addEventListener("click", (event) => {
        event.stopPropagation();
        showWordPopover(event.currentTarget, details, true);
      });
      block.append(mark);
    });
    container.append(block);
  });
  if (!payload.paragraphs?.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No selectable text was extracted from these pages.";
    container.append(empty);
  }
  const controls = element("interactive-chunk-controls");
  if (payload.chunk) {
    const chunk = payload.chunk;
    controls.classList.remove("hidden");
    element("interactive-page-status").textContent =
      `Pages ${chunk.start_page}–${chunk.end_page} of ${chunk.total_pages}`;
    element("previous-reader-chunk").disabled = state.interactiveChunkHistoryIndex <= 0;
    element("next-reader-chunk").disabled = !chunk.has_next;
  } else {
    controls.classList.add("hidden");
  }
}

function showWordPopover(target, details, lookupInContext = false) {
  const popover = element("word-popover");
  popover.replaceChildren();
  popover.classList.remove("hidden");
  const targetRect = target.getBoundingClientRect();
  const maxPopoverHeight = Math.min(window.innerHeight * 0.65, 500);
  popover.style.left = `${Math.min(window.innerWidth - 330, Math.max(12, targetRect.left))}px`;
  popover.style.top = targetRect.bottom + maxPopoverHeight + 8 <= window.innerHeight
    ? `${targetRect.bottom + 8}px`
    : `${Math.max(12, targetRect.top - maxPopoverHeight - 8)}px`;
  const title = document.createElement("strong");
  title.textContent = `${details.word} · ${details.cefr}`;
  const meanings = details.basic_definitions || [];
  if (meanings.length) {
    const list = document.createElement("ol");
    list.className = "definition-list";
    meanings.forEach((item) => {
      const row = document.createElement("li");
      if (item.pos) {
        const partOfSpeech = document.createElement("span");
        partOfSpeech.className = "pos";
        partOfSpeech.textContent = item.pos;
        row.append(partOfSpeech);
      }
      row.append(document.createTextNode(item.definition));
      list.append(row);
    });
    popover.append(title, list);
  } else {
    const meaning = document.createElement("p");
    meaning.textContent = details.basic_definition || "Baseline meaning not cached.";
    popover.append(title, meaning);
  }
  if (lookupInContext) {
    const paragraph = target.closest(".reading-paragraph");
    const sentence = paragraph?.textContent || "";
    const button = document.createElement("button");
    button.className = "secondary";
    button.textContent = "Looking in context…";
    button.disabled = true;
    popover.append(button);
    showStatus(`Looking up ${details.word} in context…`);
    state.backend.lookupContext(JSON.stringify({
      word: details.word,
      sentence,
      source_path: state.interactiveDocument.source_path,
      source_reference: paragraph?.dataset.page
        ? `Page ${paragraph.dataset.page}, paragraph ${paragraph.dataset.paragraph || 1}`
        : `Paragraph ${paragraph?.dataset.paragraph || 1}`,
      baseline_meanings: meanings.map((item) => item.definition),
    }));
  } else {
    const button = document.createElement("button");
    button.className = "text-button";
    button.textContent = "Ask in context";
    button.addEventListener("click", () => showWordPopover(target, details, true));
    popover.append(button);
  }
}

function renderCandidates(payload) {
  state.document = payload;
  state.candidates = payload.candidates || [];
  state.candidateIndex = 0;
  element("candidate-title").textContent = `${payload.label} · ${state.candidates.length} candidates`;
  const list = element("candidate-list");
  list.replaceChildren();
  state.candidates.forEach((candidate, index) => {
    const label = document.createElement("label");
    label.className = "candidate-option";
    label.dataset.index = String(index);
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.value = candidate.word;
    const word = document.createElement("span");
    word.textContent = candidate.word;
    const count = document.createElement("small");
    count.textContent = `${candidate.count}×`;
    label.append(checkbox, word, count);
    list.append(label);
  });
  element("candidate-panel").classList.remove("hidden");
  element("triage-result").classList.add("hidden");
  updateSelectionCount();
  list.focus();
}

function updateSelectionCount() {
  const count = element("candidate-list").querySelectorAll("input:checked").length;
  element("candidate-count").textContent = `${count} selected`;
  document.querySelectorAll(".candidate-option").forEach((option, index) => {
    option.classList.toggle("focused", index === state.candidateIndex);
  });
}

function moveCandidate(delta) {
  if (!state.candidates.length) return;
  state.candidateIndex = Math.max(0, Math.min(state.candidates.length - 1, state.candidateIndex + delta));
  const row = element("candidate-list").children[state.candidateIndex];
  row.scrollIntoView({ block: "nearest" });
  updateSelectionCount();
}

function toggleCandidate(index) {
  const row = element("candidate-list").children[index];
  if (!row) return;
  const checkbox = row.querySelector("input");
  checkbox.checked = !checkbox.checked;
  state.candidateIndex = index;
  updateSelectionCount();
}

function showReviewCard() {
  const card = state.cards[state.cardIndex];
  const container = element("review-card");
  if (!card) {
    element("review-progress").textContent = "";
    const empty = document.createElement("div");
    empty.className = "empty-state";
    const icon = document.createElement("span");
    icon.textContent = "✓";
    const heading = document.createElement("h3");
    heading.textContent = "All caught up";
    const text = document.createElement("p");
    text.textContent = "No cards are due right now. Come back when it is time for your next review.";
    const button = document.createElement("button");
    button.className = "secondary";
    button.textContent = "Refresh due cards";
    button.addEventListener("click", () => state.backend.loadDueCards());
    empty.append(icon, heading, text, button);
    container.replaceChildren(empty);
    return;
  }
  state.revealed = false;
  state.reviewProcessing = false;
  element("review-progress").textContent = `Card ${state.cardIndex + 1} of ${state.cards.length}`;
  const content = document.createElement("div");
  const word = document.createElement("div");
  word.className = "review-word";
  word.textContent = card.word;
  const speak = document.createElement("button");
  speak.className = "secondary";
  speak.textContent = "Speak";
  speak.addEventListener("click", () => speakWord(card.word));
  const label = document.createElement("label");
  label.className = "recall-label";
  label.htmlFor = "recall-answer";
  label.textContent = "Try to recall its meaning before revealing";
  const recall = document.createElement("textarea");
  recall.id = "recall-answer";
  recall.className = "recall-input";
  recall.placeholder = "Write a short meaning (optional)…";
  const controls = document.createElement("div");
  controls.className = "review-controls";
  const reveal = document.createElement("button");
  reveal.id = "reveal-meaning";
  reveal.className = "primary";
  reveal.textContent = "Reveal meaning";
  reveal.addEventListener("click", () => {
    const guess = recall.value.trim();
    if (!guess) {
      revealReview(card);
      return;
    }
    reveal.disabled = true;
    reveal.textContent = "Checking recall…";
    showStatus("Checking your recall…");
    state.backend.evaluateRecall(JSON.stringify({ word: card.word, guess }));
  });
  controls.append(reveal);
  content.append(word, speak, label, recall, controls);
  container.replaceChildren(content);
}

function revealReview(card, feedback = null) {
  if (state.revealed) return;
  state.revealed = true;
  const container = element("review-card");
  container.querySelector(".recall-label")?.remove();
  container.querySelector(".recall-input")?.remove();
  container.querySelector(".review-controls")?.remove();
  const definitions = document.createElement("div");
  definitions.className = "review-definitions";
  const title = document.createElement("p");
  title.textContent = "Definitions";
  definitions.append(title);
  (card.definitions || []).forEach((item) => {
    const line = document.createElement("p");
    line.textContent = `${item.pos ? `[${item.pos}] ` : ""}${item.definition}`;
    definitions.append(line);
  });
  if (card.examples) {
    const examples = document.createElement("p");
    examples.textContent = `Examples: ${card.examples}`;
    definitions.append(examples);
  }
  if (feedback) {
    const coach = document.createElement("div");
    coach.className = "example-box";
    coach.textContent = `Coach: ${feedback}`;
    container.append(coach);
  }
  const ratingTitle = document.createElement("p");
  ratingTitle.className = "recall-label";
  ratingTitle.textContent = "How well did you remember? Choose 1–4";
  const ratings = document.createElement("div");
  ratings.className = "rating-row";
  [
    ["1", "Again"],
    ["2", "Hard"],
    ["3", "Good"],
    ["4", "Easy"],
  ].forEach(([value, name]) => {
    const button = document.createElement("button");
    button.className = `secondary rating-${value}`;
    button.textContent = `${value} · ${name}`;
    button.addEventListener("click", () => rateCard(Number(value)));
    ratings.append(button);
  });
  ratings.firstElementChild.focus();
  container.append(definitions, ratingTitle, ratings);
}

function rateCard(rating) {
  const card = state.cards[state.cardIndex];
  if (!card || !state.revealed || state.reviewProcessing) return;
  state.reviewProcessing = true;
  state.backend.submitReview(JSON.stringify({ word: card.word, rating }));
}

function renderTriage(result) {
  const panel = element("triage-result");
  panel.replaceChildren();
  const heading = document.createElement("h3");
  heading.textContent = "Selection processed";
  const added = document.createElement("p");
  added.textContent = `Added ${result.added_words.length} word${result.added_words.length === 1 ? "" : "s"} to your dictionary.`;
  panel.append(heading, added);
  if (result.glossary) {
    const glossary = document.createElement("pre");
    glossary.className = "example-box";
    glossary.textContent = result.glossary;
    panel.append(glossary);
  }
  if (result.failures && result.failures.length) {
    const failed = document.createElement("p");
    failed.className = "muted";
    failed.textContent = result.failures.map((item) => `${item.word}: ${item.error}`).join(" · ");
    panel.append(failed);
  }
  panel.classList.remove("hidden");
  element("candidate-panel").classList.add("hidden");
  showStatus("Vocabulary selection saved.");
}

function onBackendEvent(name, payloadText) {
  let payload;
  try {
    payload = JSON.parse(payloadText);
  } catch (error) {
    showStatus(`Invalid response from the app backend: ${error.message}`, true);
    return;
  }
  if (name.endsWith(".error")) {
    if (name === "review.error") state.reviewProcessing = false;
    if (name.startsWith("interactive-chunk")) {
      state.pendingInteractiveChunk = null;
      state.interactiveChunkPrefetches.clear();
    }
    if (name === "recall.error") {
      const reveal = element("reveal-meaning");
      if (reveal) {
        reveal.disabled = false;
        reveal.textContent = "Reveal meaning";
      }
    }
    showStatus(payload.message || "The operation failed.", true);
    return;
  }
  if (name === "lookup") {
    renderWord(payload);
    showStatus(`Loaded ${payload.word}.`);
  } else if (name === "interactive-document") {
    if (payload.session_id !== state.pendingInteractiveSessionId) return;
    state.interactiveChunks.clear();
    state.interactiveChunkCacheBytes = 0;
    state.interactiveChunkHistory = [];
    state.interactiveChunkHistoryIndex = -1;
    state.interactiveChunkPrefetches.clear();
    state.pendingInteractiveChunk = null;
    const chunk = payload.chunk;
    state.interactiveSession = {
      id: payload.session_id,
      path: payload.source_path,
      rangeStart: chunk?.range_start ?? payload.page_from ?? 1,
      rangeEnd: chunk?.range_end ?? payload.page_to ?? chunk?.total_pages,
      pageFrom: payload.page_from,
      pageTo: payload.page_to,
    };
    activateInteractiveChunk(payload);
    showStatus(`Opened ${payload.label} in the interactive reader.`);
  } else if (name === "interactive-chunk" || name === "interactive-chunk-prefetch") {
    if (payload.session_id !== state.interactiveSession?.id) return;
    const startPage = payload.chunk.start_page;
    state.interactiveChunkPrefetches.delete(startPage);
    cacheInteractiveChunk(payload);
    if (state.pendingInteractiveChunk === startPage) {
      state.pendingInteractiveChunk = null;
      activateInteractiveChunk(payload);
    }
  } else if (name === "context") {
    const popover = element("word-popover");
    popover.replaceChildren();
    const title = document.createElement("strong");
    title.textContent = payload.source?.context_hash || "Context saved";
    const definition = document.createElement("p");
    definition.textContent = payload.definition;
    popover.append(title, definition);
    if (payload.example) {
      const example = document.createElement("p");
      example.className = "muted";
      example.textContent = payload.example;
      popover.append(example);
    }
    const cancel = document.createElement("button");
    cancel.className = "text-button";
    cancel.textContent = "Cancel recall";
    cancel.addEventListener("click", () => {
      popover.classList.add("hidden");
      state.pendingQueueWord = state.pendingQueueWord || payload.word;
      if (state.queueTimer) window.clearTimeout(state.queueTimer);
      state.backend.denyReviewWord(JSON.stringify({ word: payload.word }));
      const notice = element("queue-denial");
      element("queue-denial-word").textContent = `${payload.word} was not added to Active Recall.`;
      notice.classList.remove("hidden");
      window.setTimeout(() => notice.classList.add("hidden"), 6000);
    });
    popover.append(cancel);
    state.pendingQueueWord = payload.word;
    if (state.queueTimer) window.clearTimeout(state.queueTimer);
    state.queueTimer = window.setTimeout(() => {
      state.backend.queueReviewWord(JSON.stringify({ word: payload.word }));
      state.pendingQueueWord = null;
    }, 3000);
  } else if (name === "queue") {
    // Queueing is silent; it is deliberately not announced as a success toast.
  } else if (name === "deny") {
    showStatus(`${payload.word} was denied and not kept for recall.`);
  } else if (name === "interactive-export") {
    const path = state.backend.saveExport(JSON.stringify(payload));
    if (path) showStatus(`Annotated Markdown saved to ${path}.`);
  } else if (name === "document") {
    renderCandidates(payload);
    showStatus(`Found ${payload.candidates.length} candidate words.`);
  } else if (name === "triage") {
    renderTriage(payload);
    if (payload.failures.length) showStatus(`${payload.failures.length} word(s) could not be looked up.`, true);
  } else if (name === "due") {
    state.cards = payload;
    state.cardIndex = 0;
    showReviewCard();
    showStatus(`${payload.length} card(s) due for review.`);
  } else if (name === "recall") {
    revealReview(state.cards[state.cardIndex], payload.feedback);
    if (!payload.feedback) showStatus("AI feedback is unavailable; showing the saved definition.");
  } else if (name === "review") {
    state.reviewProcessing = false;
    state.cardIndex += 1;
    showReviewCard();
    state.backend.loadStats();
  } else if (name === "stats") {
    renderStats(payload);
  } else if (name === "ai-settings") {
    renderAISettings(payload);
    showStatus("AI settings loaded.");
  } else if (name === "ai-settings-saved") {
    renderAISettings(payload);
    showStatus("AI settings saved.");
  } else if (name === "ai-key-saved" || name === "ai-key-cleared") {
    renderAISettings(payload);
    showStatus(name === "ai-key-saved" ? "API key saved in the system keyring." : "Saved API key removed.");
  } else if (name === "ai-test") {
    showStatus(`${payload.message}: ${payload.response}`);
  }
}

function bindInterface() {
  document.querySelectorAll("[data-view]").forEach((button) => {
    button.addEventListener("click", () => showView(button.dataset.view));
  });
  document.querySelectorAll("[data-go]").forEach((button) => {
    button.addEventListener("click", () => showView(button.dataset.go));
  });
  element("choose-document").addEventListener("click", () => {
    state.backend.chooseDocument((path) => {
      if (path) element("document-path").value = path;
    });
  });
  element("extract-document").addEventListener("click", () => {
    const path = element("document-path").value.trim();
    if (!path) {
      showStatus("Choose a document first.", true);
      return;
    }
    showStatus("Extracting candidates locally…");
    const integerOption = (id) => element(id).value ? Number(element(id).value) : null;
    state.backend.extractDocument(JSON.stringify({
      path,
      page_from: integerOption("page-from"),
      page_to: integerOption("page-to"),
      limit: integerOption("word-limit"),
    }));
  });
  element("open-interactive-reader").addEventListener("click", () => {
    const path = element("document-path").value.trim();
    if (!path) {
      showStatus("Choose a document first.", true);
      return;
    }
    showStatus("Opening the interactive reader…");
    const integerOption = (id) => element(id).value ? Number(element(id).value) : null;
    state.pendingInteractiveSessionId =
      `${Date.now()}-${++state.interactiveSessionCounter}`;
    state.backend.loadInteractiveDocument(JSON.stringify({
      path,
      page_from: integerOption("page-from"),
      page_to: integerOption("page-to"),
      session_id: state.pendingInteractiveSessionId,
    }));
  });
  element("previous-reader-chunk").addEventListener("click", () => navigateInteractiveChunk(-1));
  element("next-reader-chunk").addEventListener("click", () => navigateInteractiveChunk(1));
  document.querySelectorAll("#cefr-bands input").forEach((input) => {
    input.addEventListener("change", () => {
      if (state.interactiveDocument) renderInteractiveDocument(state.interactiveDocument);
    });
  });
  element("export-reading").addEventListener("click", () => {
    if (!state.interactiveDocument) {
      showStatus("Open the interactive reader before exporting.", true);
      return;
    }
    state.backend.exportInteractiveMarkdown(JSON.stringify({
      source_path: state.interactiveDocument.source_path,
      page_from: state.interactiveSession?.pageFrom ?? null,
      page_to: state.interactiveSession?.pageTo ?? null,
      bands: selectedBands(),
    }));
  });
  document.addEventListener("click", (event) => {
    if (!event.target.closest("#word-popover") && !event.target.closest(".cefr-word")) {
      element("word-popover").classList.add("hidden");
    }
  });
  element("select-all").addEventListener("click", () => {
    const checks = [...element("candidate-list").querySelectorAll("input")];
    const newState = !checks.every((checkbox) => checkbox.checked);
    checks.forEach((checkbox) => { checkbox.checked = newState; });
    updateSelectionCount();
  });
  element("candidate-list").addEventListener("change", updateSelectionCount);
  element("candidate-list").addEventListener("click", (event) => {
    const row = event.target.closest(".candidate-option");
    if (row) {
      state.candidateIndex = Number(row.dataset.index);
      updateSelectionCount();
    }
  });
  element("confirm-selection").addEventListener("click", () => {
    if (!state.document) return;
    const selected = [...element("candidate-list").querySelectorAll("input:checked")].map((check) => check.value);
    showStatus("Saving selected words and preparing the glossary…");
    state.backend.completeTriage(JSON.stringify({
      document_id: state.document.document_id,
      selected_words: selected,
      mark_remaining_known: element("mark-remaining").checked,
      generate_glossary: element("make-glossary").checked,
      save_glossary_file: element("save-glossary").checked,
    }));
  });
  element("lookup-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const word = element("lookup-word").value.trim();
    if (word) {
      showStatus(`Looking up ${word}…`);
      state.backend.lookupWord(JSON.stringify({ word }));
    }
  });
  element("load-review").addEventListener("click", () => {
    showStatus("Loading due cards…");
    state.backend.loadDueCards();
  });
  element("refresh-stats").addEventListener("click", () => state.backend.loadStats());
  element("ai-settings-form").addEventListener("submit", (event) => {
    event.preventDefault();
    showStatus("Saving AI settings…");
    state.backend.saveAISettings(JSON.stringify({
      provider: element("ai-provider").value,
      endpoint: element("ai-endpoint").value.trim(),
      model: element("ai-model").value.trim(),
    }));
  });
  element("test-ai-connection").addEventListener("click", () => {
    showStatus("Testing the AI endpoint…");
    state.backend.testAIConnection(JSON.stringify({
      provider: element("ai-provider").value,
      endpoint: element("ai-endpoint").value.trim(),
      model: element("ai-model").value.trim(),
    }));
  });
  element("set-api-key").addEventListener("click", () => {
    state.backend.setAPIKey();
  });
  element("clear-api-key").addEventListener("click", () => {
    state.backend.clearAPIKey();
  });
  document.addEventListener("keydown", (event) => {
    const target = event.target;
    const candidateOption = state.activeView === "reader"
      && target instanceof Element
      && target.closest(".candidate-option");
    const editing = target instanceof HTMLInputElement
      || target instanceof HTMLTextAreaElement
      || target.isContentEditable;
    if (editing && !candidateOption) {
      if (event.key === "Escape" && state.activeView === "reader") {
        element("candidate-list").focus();
      }
      return;
    }
    if (state.activeView === "reader" && !element("candidate-panel").classList.contains("hidden")) {
      if (event.key === "ArrowDown" || event.key.toLowerCase() === "j") {
        event.preventDefault();
        moveCandidate(1);
      } else if (event.key === "ArrowUp" || event.key.toLowerCase() === "k") {
        event.preventDefault();
        moveCandidate(-1);
      } else if (event.key === "PageDown") {
        event.preventDefault();
        moveCandidate(10);
      } else if (event.key === "PageUp") {
        event.preventDefault();
        moveCandidate(-10);
      } else if (event.key === " ") {
        event.preventDefault();
        toggleCandidate(state.candidateIndex);
      } else if (event.key.toLowerCase() === "a") {
        event.preventDefault();
        element("select-all").click();
      } else if (event.key === "Enter") {
        event.preventDefault();
        element("confirm-selection").click();
      } else if (event.key === "Escape" || event.key.toLowerCase() === "q") {
        event.preventDefault();
        element("candidate-panel").classList.add("hidden");
        showStatus("Selection cancelled.");
      }
    } else if (state.activeView === "review" && state.cards[state.cardIndex]) {
      if (event.key === "Enter" && !state.revealed) {
        event.preventDefault();
        revealReview(state.cards[state.cardIndex]);
      } else if (state.revealed && ["1", "2", "3", "4"].includes(event.key)) {
        event.preventDefault();
        rateCard(Number(event.key));
      } else if (event.key === "Escape" || event.key.toLowerCase() === "q") {
        showView("home");
      }
    }
  });
}

new QWebChannel(qt.webChannelTransport, (channel) => {
  state.backend = channel.objects.backend;
  state.backend.event.connect(onBackendEvent);
  bindInterface();
  state.backend.loadStats();
});
