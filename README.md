# Inroad

**An AI agent that helps a student make inroads into the AI industry.**

Every morning it scans AI news, decides what is worth reading, reads those articles and writes a short brief. Each story comes with a question worth raising in a comment, so you can join the conversation with something useful to say.

| Stage | What it does | Status |
|---|---|---|
| 1. Daily AI brief | Finds, reads and summarises the stories that matter | Built |
| 2. Comment coach | You paste a post, it researches the product and drafts thoughtful comments | Planned |
| 3. Job finder | Matches internships to your profile and builds a tailored LaTeX resume | Planned |
| 4. Application helper | Fills in the form, then you check it and submit | Planned |

## Start in VS Code

You need Python 3.10 or newer.

1. Open this folder in VS Code.
2. Copy `.env.example`, name the copy `.env`, and add a free [Gemini](https://aistudio.google.com/) or [Groq](https://console.groq.com/) key.
3. Press **Ctrl+Shift+B** once. This installs everything, makes the first brief and, on Windows, schedules the agent for 8:00 every day.

After that it runs by itself. If the laptop was off at 8:00, it runs when you next log in. To stop it, use **Terminal > Run Task > Switch Inroad off**. If you move the folder, press Ctrl+Shift+B again.

Without a key you still get a brief, ranked by rules and without AI summaries.

## How the brief is made

```mermaid
flowchart LR
    A[Read 8 sources] --> B[Merge duplicates, drop old and seen]
    B --> C{AI editor picks what to read}
    C --> D[Open the articles]
    D --> E[AI writes the stories]
    E --> F{Every number in the source?}
    F -- yes --> G[Brief]
    F -- no --> H[Use the feed's own summary] --> G
```

- **It checks numbers.** If a summary contains a number that isn't in the article, that summary is thrown away and the footer says so. This does not catch every kind of mistake, so open the source before you quote a story.
- **It keeps going.** A dead feed, a failed AI call or an unreadable article is noted in the footer, and you still get a brief.
- **It doesn't repeat itself.** Stories already reported are remembered in `output/seen.db`.

Sources, number of stories and time window are in `config.yaml`.

## Your data

`private/`, `.env` and `output/` are ignored by Git. The AI provider receives your headline, interests and project summaries, never your name, email or phone number. Free API tiers may use what you send to improve their products.

Inroad does not browse, scrape or post on LinkedIn, because LinkedIn's rules don't allow unapproved automation.

## Tests

Use **Terminal > Run Task > Run the tests**, or `python -m pytest -q`. They need no internet and no key.
