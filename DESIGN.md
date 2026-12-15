---
name: Cube Coach
colors:
  background: "#0F172A"
  card: "#1B2336"
  card-raised: "#2A3449"
  line: "#334155"
  text: "#F8FAFC"
  text-muted: "#B6C2D4"
  text-faint: "#94A3B8"
  accent: "#8E9AFB"
  good: "#22C55E"
  warn: "#F59E0B"
  danger: "#EA303A"
typography:
  timer:
    fontFamily: Plus Jakarta Sans
    fontWeight: 800
    fontSize: 230
  title:
    fontFamily: Plus Jakarta Sans
    fontWeight: 800
    fontSize: 34
  scramble:
    fontFamily: Plus Jakarta Sans
    fontWeight: 600
    fontSize: 34
  stat-value:
    fontFamily: Plus Jakarta Sans
    fontWeight: 800
    fontSize: 34
  label:
    fontFamily: Plus Jakarta Sans
    fontWeight: 700
    fontSize: 17
  body:
    fontFamily: Plus Jakarta Sans
    fontWeight: 600
    fontSize: 15
rounded:
  card: 22
  control: 999
  sticker: 3
spacing:
  edge: 40
  gap: 16
  section: 18
  card-inset: 28
---

## Overview

A practice tool used in the hand: one big number, one scramble, and the averages a cuber checks between solves.
Dark slate because it is used at a desk or on a sofa, often in the evening, with a cube in both hands. Quiet chrome,
so the time and the scramble carry the screen. One indigo accent, chosen because it is no cube colour; green means
"done" or "ready", red means "holding" or "delete", amber means a +2.

Units are layout units on a 1800 x 906 canvas. The PC window and the phone both scale that canvas to fit; the phone
fits it inside the safe area (clear of the Dynamic Island and the home bar).

## Colors

- **Background (#0F172A):** the ground of every screen.
- **Card (#1B2336):** every panel, with a thin **line (#334155)** edge. Elevation is declared once: edge, no shadow.
- **Card raised (#2A3449):** controls sitting on a card.
- **Text / muted / faint:** all clear 4.5:1 on background, card and card raised.
- **Accent (#8E9AFB):** the selected tab or choice, and the one main action on a screen. Text on it is background.
- **Cube colours** only ever appear as stickers (scramble pictures, the coach), never as interface colour.

## Typography

Plus Jakarta Sans (OFL, shipped in `fonts/`). The timer digits sit in equal-width cells so a running time never
wiggles. Weight and size make hierarchy; no gradient text, no all-caps eyebrows above headings.

## Layout

- 40 units from every edge. Tab bar centred at the bottom (taller on the phone: 84 units).
- Cards: radius 22. Controls: full pills.
- While the timer is holding or running, only the number shows.

## Components

- **Tab bar:** Timer, Times, Stats, Sessions, Coach. The coach screen carries a compact copy at the top.
- **Segmented control:** a card-coloured pill with the current choice lit in accent.
- **Buttons:** card-raised pills; danger red for delete; accent for the one main action.
- **Solve card (Times):** time in the middle (amber for +2, red for DNF), date under it, accent dot for a note.
- **Pop-ups:** used only for one solve's details, an average's solves, moving solves and making a session.

## Touch

On the phone every control is at least 46 layout units tall, and a tap within 28 units of a control still hits it,
so targets come to roughly 44 points. The control under the finger lights for a moment.
