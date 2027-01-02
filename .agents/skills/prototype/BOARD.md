# Prototype board

One HTML file that holds a whole flow: every screen side by side, scenarios to click through, and choices that recombine the screens. Use it when no running app can host the variants, or when people review and comment on a shared page. For variants of one screen inside an existing app, [UI.md](UI.md) is shorter.

Start from [assets/board.html](assets/board.html): copy it, replace the part marked THE APP, keep the part marked THE HARNESS. Everything stays in that one file (fonts and images inline), because a published page may not load anything from elsewhere. Simulate the slow and the failing parts too (progress, permission, no results), with realistic made-up data, since that is where flows break.

## Board, scenarios, variants

- **Board.** "All screens" shows each screen as a still, drawn from its own prepared state (`snap`). A state that lasts a moment, such as a progress step, gets its own still, so people can comment on it without catching it live.
- **Guided scenarios.** One per core job, written as steps that name what to press. The page outlines the next control, and a step ticks itself off when its `done(state)` holds, so the reviewer uses the real control rather than a "next" button. `only` limits a scenario to one device.
- **Composable variants.** Put each open choice in the panel as its own group instead of building whole alternative pages: `pick: 'one'` for an exclusive choice, `pick: 'any'` for independent toggles. The screens are drawn from the choices, so every combination works.

## Stable screen ids

Comments attach to an element of the page. They survive a switch or a republish only while that element keeps its id and place:

- A screen's id is `<device>-<screen>`, named after what the screen is for, never after a variant or a number.
- A screen that no choice replaces has no `when` and keeps its id in every combination.
- A screen that a choice replaces gets one id per option (`add-page`, `add-inline`), so a comment on one option never lands on the other.
- What a variant adds to a shared screen carries `data-variant` and comes after the shared parts, so it doesn't move them.
- Don't rename or reuse an id once the page is published.

## The gate

Run it before every publish, the small ones included, because a one-line change to shared drawing code can break a screen nobody opened:

```sh
uv run <this skill's folder>/scripts/check_board.py <board.html> --shots <dir>
```

[scripts/check_board.py](scripts/check_board.py) runs headless Chromium over every device and variant combination:

- **By hand:** real clicks, and real taps and swipes on a touch device, through each scenario to its end; each board tile opens its screen; each variant button switches.
- **Ids:** each shared screen is present in every combination with its controls in the same place.
- **Layout:** no clipped text, covered or off-screen control, or sideways scroll at 1440, 1024 and 390 px wide.
- **Accessibility:** no WCAG A/AA violation that `axe` finds, in light and in dark mode.
- **One file:** no page error and no request to the network.

Exit 1 blocks the publish: fix the page, never the check's list. A behaviour the scenarios don't reach (typed text that must survive a switch, undo, a range picked by dragging) gets a scenario of its own, so the next run covers it.

The gate reads the page through `window.PROTOTYPE` and the `h-…` buttons at the end of the template, so a page not made from the template passes only if it offers the same.

**Say what was not checked.** The gate can't tell whether the page looks right. Open the `--shots` pictures if you can view images. If nobody did, the publish message says "Pixels were not visually inspected" beside the gate's result, so the reviewer knows that a green gate says nothing about looks.
