# Random Typo

[한국어](README.md) · [日本語](README.ja.md) · **English**

After a while, I caught myself skimming the products I built with AI. I made this skill to hide 0–2 random typos in the work so I'd have a reason to read it from beginning to end.

## Install

With Node.js 22.20 or later, run this in your project directory.

```sh
npx skills add gilhyun/random-typo
```

## Usage

Installing the skill leaves it off. Send one of these commands to the AI you're working with.

- `start` — Hide typos once in the app or website copy people see, or in the body of your current manuscript. If you haven't created it yet, the round waits for your next piece of work.
- `stop` — Automatically restore the original spelling of any remaining planted typos and end the round.
- `hint` — Get a clue about where to look as you reveiw the remaining text.

If you fix every planted typo yourself, the round ends the next time the AI checks the work. Only another `start` can add new typos.

<!-- random-typo RT-EN-BA -->
