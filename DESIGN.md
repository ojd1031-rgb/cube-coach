---
name: Cube Coach
look: Ink
colors:
  background: "#F4F4F1"
  card: "#FFFFFF"
  card-raised: "#EEEDE9"
  line: "#E4E3DE"
  ink: "#18181B"
  text-muted: "#5C5C63"
  text-faint: "#6C6C73"
  holding: "#85858C"
  good: "#15803D"
  warn: "#C2410C"
  danger: "#DC2626"
  tab-off: "#A1A1AA"
  on-camera-accent: "#818CF8"
typography:
  timer:
    fontFamily: Plus Jakarta Sans
    fontWeight: 800
    fontSize: 96pt (phone)
  title:
    fontFamily: Plus Jakarta Sans
    fontWeight: 800
    fontSize: 30pt
  scramble:
    fontFamily: Plus Jakarta Sans
    fontWeight: 600
    fontSize: 19pt
  body:
    fontFamily: Plus Jakarta Sans
    fontWeight: 600
    fontSize: 14-16pt
rounded:
  card: 20
  control: 999
  sticker: 3
---

## Overview

A practice tool used in the hand: one big number, one scramble, and the averages a cuber checks between solves.
"Ink" look: a warm off-white ground, flat white cards with a hairline edge (no floating shadows), and ink
(near-black) for whatever is chosen or pressed. Only things that float (the tab bar, pop-ups, the toast, swipe labels)
get a soft shadow. Green means "ready" or "best"; amber means a +2; red means DNF or delete. Marks drawn over the live
camera use a light indigo, since ink would vanish on a dark room.

The phone's timer tabs are a normal web page (web/app.js, app.css); the Coach tab and the PC app are drawn by the PC
app's Python with the same colours (cube_coach.pyw).

## Indicators

Every action shows that it happened:
- **Finger down (or space):** everything but the number hides and it reads 0.00 in red at once, until held long
  enough. Moving the finger while it's red makes it a swipe and brings everything back.
- **Ready:** the 0.00 turns green: let go and the clock starts. From green nothing cancels the start: not the finger
  sliding as it lifts, not the phone taking the touch away. Touches in the first half second don't stop the clock. No bar and no words while holding.
- **Solving:** everything but the number hides; "Tap anywhere to stop" stays faint under it.
- **Stopped:** the time gives a small bump. A +2 or DNF is written under the time ("+2 penalty · was 12.34").
- **Swipes:** with no solve showing (0.00) only right (new scramble) does anything. The time follows the finger; a label shows what letting go will do and fills with colour once the
  slide is far enough.
- **Sync:** a small pill top right on the Timer: Syncing (blinking), Synced (green), Offline / Sync problem (amber).
- **Swipe left:** a short one brings up the Delete button, a long one (160 px, the label turns red) deletes at once.
- **Deletes:** a dark toast with Undo for a few seconds. Session changes and copies get a toast too.
- **Presses:** buttons dim while held, cards darken a shade; the lit tab moves at once.

## Layout

- Phone: 18 pt side margins; the tab bar is a floating ink capsule just above the home bar, the lit tab a white pill.
- Cards: radius 20. Controls: full pills. Segmented controls: a light track with the choice as a white pill.
- While the timer is solving or inspecting, only the number (and its note) shows.

## Flashcards (phone)

Tapping a case on the Coach sheet opens its flashcards (`cards.js`, data `cards.json` from `update_web.py`):
- One card per move, all on one screen; cards shrink to fit (Na Perm, 21 moves, still fits). Rows follow the
  algorithm's chunks, named ones labelled (Sexy move, Sune ...), then a Result card.
- Each card shows the real cube just before its move, yellow on top and green in front, nothing faded, so each card
  starts where the last one ended. An ink arrow runs over the layer that turns; an indigo dot marks where the finger
  pushes.
- Play runs the whole algorithm on one bigger cube under the cards; the card for the move playing gets an ink ring
  and a faint indigo tint, the cards themselves stay still. A tap on a card plays from there; the speed slider runs
  from 1.8 s down to 0.25 s a turn. Beside the cube, the move's finger is named and lit on a hand.
- The small "▶ m:ss" pill opens the video at that time. Offline it says the video needs internet.
- Puzzle, beside Play, opens that case's own set scrambles (one F2L pair out, then two) and no other case's.
- A sideways swipe, either way, slides the top screen off with the finger: the puzzle first, then the cards. The app never
  adds pages to the history on an iPhone, or iOS takes the swipe over and shows a blank picture.

## Touch

Controls are at least 38 pt tall. Taps on the timer never start it: only a hold until green does.
