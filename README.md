# Inroad

**An AI agent that helps a student make inroads into the AI industry.**

Every morning it reads the news and thousands of internship posts, then shows a pop-up in the corner of your screen. Click **Open** to see that day's page, saved as `output/Inroad-YYYY-MM-DD.html`, with three sections:

| Section | What you get |
|---|---|
| **News** | What matters in AI and across computer science and engineering, in plain English |
| **Comment** | LinkedIn posts by companies you could join, or people who work there, with a link to the exact post and drafts written for it |
| **Apply** | Internships that fit your profile, each with its own one-page resume (PDF and LaTeX) |

It never posts or applies for you. The last click is always yours.

## Start in VS Code

You need Python 3.10 or newer.

1. Open this folder in VS Code.
2. Copy `.env.example`, name the copy `.env`, and add a free [Gemini](https://aistudio.google.com/) or [Groq](https://console.groq.com/) key.
3. Copy `profile.example.yaml` to `private/profile.yaml` and fill in your own details. Resumes are built only from this file.
4. Press **Ctrl+Shift+B** once. This installs everything, makes the first page and, on Windows, schedules the agent for 8:00 every day.

For the Comment section, also add a free [Tavily](https://app.tavily.com) key to `.env`. Without one, its search limit is usually reached before any posts are found.

After that it runs by itself. If the laptop was off at 8:00, it runs when you next log in. To stop it, use **Terminal > Run Task > Switch Inroad off**. If you move the folder, press Ctrl+Shift+B again.

Without a key you still get news and internships ranked by rules, but no summaries, comment drafts or fit checks.

## How it works

```mermaid
flowchart LR
    A[AI and computing feeds] --> B[Merge, drop old and seen] --> C{AI picks what to read} --> D[Read the articles]
    D --> E[Write the news]
    P[Web search for public LinkedIn posts] --> F[Pick posts and draft comments]
    G[Internship lists and career pages] --> H[Filter by role, place and season] --> I[Read the postings]
    I --> J{AI checks fit and eligibility} --> K[Tailor a resume from your facts]
    E & F & K --> L{Checks} --> M[One page + pop-up]
```

**The checks**
- A news summary with a number that isn't in the article is replaced by the feed's own text.
- A comment draft is dropped if it is generic, mentions hiring or claims you used the product.
- A reworded resume line goes back to your original fact if it adds a new tool, number or boast.
- These checks don't catch everything, so read before you post or send.

Settings and sources are in `config.yaml`. The internship lists come from [speedyapply](https://github.com/speedyapply) and [SimplifyJobs](https://github.com/SimplifyJobs).

## Your data

`private/`, `.env` and `output/` are ignored by Git. The AI provider receives your education, skills, work and projects, never your name, email or phone number. Free API tiers may use what you send to improve their products.

Inroad does not browse, scrape or post on LinkedIn, because LinkedIn's rules don't allow unapproved automation. It finds public posts through a web search service ([Tavily](https://tavily.com)) and gives you the link to open yourself.

## Tests

Use **Terminal > Run Task > Run the tests**, or `python -m pytest -q`. They need no internet and no key.

## License

The code is under the [MIT License](LICENSE).
