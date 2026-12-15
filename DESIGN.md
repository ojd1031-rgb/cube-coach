---
name: Cube Coach
colors:
  background: "#F2F2F7"
  card: "#FFFFFF"
  card-raised: "#E9E9EF"
  line: "#E0E0E6"
  text: "#1C1C1E"
  text-muted: "#55555C"
  text-faint: "#6C6C74"
  accent: "#4F46E5"
  good: "#15803D"
  warn: "#B46400"
  danger: "#EA303A"
  shadow: "#282C50"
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
Light, like CubeTime on the iPhone: an iOS-grey ground with white glass cards that float on soft shadows (Liquid
Glass used only as a material for panels and the tab bar; content sits on it, never behind it). Quiet chrome, so the
time and the scramble carry the screen. One indigo accent, chosen because it is no cube colour; green means "done" or
"ready", red means "holding" or "delete", amber means a +2. Text over the live camera stays light on dark bubbles.

Units are layout units. The PC uses a 1800 x 906 canvas; the phone is held upright and uses a 900 x 1740 canvas
(`use_portrait`), fitted inside the safe area (clear of the Dynamic Island and the home bar). Upright, the coach's
panel and the Algorithms sheet are drawn 1.4x bigger so they stay readable.

## Colors

- **Background (#F2F2F7):** the ground of every screen.
- **Card (#FFFFFF):** every panel: white glass with a hairline **line (#E0E0E6)** edge and one soft shadow
  (offset 8, blur 16), worked out at quarter size so it stays cheap on the phone.
- **Card raised (#E9E9EF):** controls sitting on a card.
- **Text / muted / faint:** all clear 4.5:1 on background, card and card raised.
- **Accent (#4F46E5):** the selected choice and the one main action on a screen. Text on it is white.
- **Cube colours** only ever appear as stickers (scramble pictures, the coach), never as interface colour.

## Typography

Plus Jakarta Sans (OFL, shipped in `fonts/`). The timer digits sit in equal-width cells so a running time never
wiggles. Weight and size make hierarchy; no gradient text, no all-caps eyebrows above headings.

## Layout

- 40 units from every edge. Tab bar centred at the bottom (taller on the upright phone: 94 units).
- Cards: radius 22. Controls: full pills.
- While the timer is holding or running, only the number shows.

## Components

- **Tab bar:** a floating glass capsule; each tab is a drawn line icon over its label, the current one tinted
  with the accent. On the PC's coach screen a compact copy sits at the top.
- **Segmented control:** a card-coloured pill with the current choice lit in accent.
- **Buttons:** card-raised pills; danger red for delete; accent for the one main action.
- **Solve card (Times):** time in the middle (amber for +2, red for DNF), date under it, accent dot for a note.
- **Pop-ups:** used only for one solve's details, an average's solves, moving solves and making a session.

## Touch

On the phone every control is at least 46 layout units tall, and a tap within 28 units of a control still hits it,
so targets come to roughly 44 points. The control under the finger lights for a moment.
