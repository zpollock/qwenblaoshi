# qwenb laoshi

qwenb laoshi is a Mandarin tutor that lives in your terminal. Built on Qwen Code, it’s a small experiment showing the tool can be more than just a coding harness.

So instead of an agent that edits your files, you get a teacher that chats. It
talks to you in intermediate level Mandarin, throws in fun topics, games and
quizzes, shows pinyin and English when you need a hand, and remembers your
progress so it grows with you. All through plain old `qwen` on the command line.

## Getting started

```bash
python3 qwenblaoshi.py
```

You'll need Python 3 and the `qwen` CLI on your PATH (a normal Qwen Code
install). No extra packages. qwenb builds its own persona and memory and pipes
it into Qwen Code each turn, so nothing else needs setting up.

Type a message to chat. Type `/commands` for the full list, or just try:

| Key | What it does |
| --- | --- |
| `/1` | Add pinyin to the last message |
| `/2` | Explain the last message in English |
| `/3` | A new Chinese word or expression |
| `/4` | A game or quiz |
| `/explain 很地道` | Open a thread explaining a phrase |
| `/tangent` | Start a side conversation without losing your place |
| `/main` / `/back` | Return to the main thread / climb one level |
| `/progress` | See your tracked level and vocabulary |

## How it works

Under the hood it's still Qwen Code, but used a bit differently. Each message
becomes a single `qwen` call with your latest context injected, and the bot
keeps its own memory between turns, so it can be a teacher shaped just for you.

- **Persona** (`persona.json`): qwenb's voice, re-read every turn so edits apply live.
- **Threads**: the main chat plus `/tangent` side threads, so a quick question
  never buries the lesson in progress.
- **Teacher progress** (`teacher.json`): your level, learned vocab and mistakes
  to review, injected each turn so the lessons build on what you already know.
- **qwenb's own mind** (`qwenb-mind.json`): a small persistent memory so qwenb
  stays itself and remembers what it has already shared.

More than anything, it's a fun way to spend time with Mandarin, and to see how
far a terminal tool like Qwen Code can stretch.

## Note

Your chat history (`qwenb-mind.json`) and learning progress (`teacher.json`)
are generated as you use the bot. They're git-ignored so your data stays yours.
