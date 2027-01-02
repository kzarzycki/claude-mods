#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["playwright==1.63.0", "axe-playwright-python==0.1.10"]
# ///
"""Check a prototype board (assets/board.html's contract) before it is published.

    uv run scripts/check_board.py <board.html> [--shots <dir>]

Headless, for every device and every variant combination, with real clicks, taps, typing and
swipes: each scenario runs to its end, each board tile opens its screen, and each shared screen
keeps its id and the place of its controls. Then every screen and the board, in light and dark
and at three window sizes: WCAG A/AA rules (axe), clipped text, covered or off-screen controls,
sideways scroll. A page error or a request to the network fails too.

Exit 0 when all hold, 1 with one FAIL line per problem. It does not judge how the page looks:
the last line says so, and --shots saves a picture of each screen for someone who can look.
BOARD.md, The gate, has what to report.
"""

import argparse
import itertools
import sys
import time
from importlib.resources import files
from pathlib import Path

SIZES = [(1440, 900), (1024, 768), (390, 844)]
WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
STEP_MS = 5000  # how long a pressed step may take to tick itself off

# Where each shared control sits: its action and its path, leaving out the parts a variant adds.
PLACES = """() => [...document.querySelectorAll('#fit [data-a], #fit input')]
  .filter(e => !e.closest('[data-variant]')).map(e => {
    const path = [];
    for (let q = e; q.id !== 'fit'; q = q.parentElement)
      path.unshift(q.tagName + [...q.parentElement.children].indexOf(q));
    return (e.dataset.a || e.id) + ' ' + path.join('>');
  })"""

LAYOUT = """() => {
  const out = [], root = document.documentElement;
  const name = e => e.tagName.toLowerCase() + ' "' +
    (e.getAttribute('aria-label') || e.textContent || e.id).trim().slice(0, 40) + '"';
  const shown = e => {
    const r = e.getBoundingClientRect(), c = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && !e.closest('[inert], svg');
  };
  if (root.scrollWidth > innerWidth) out.push('the page scrolls sideways');
  const ids = [...document.querySelectorAll('[id]')].map(e => e.id);
  for (const id of ids.filter((x, i) => ids.indexOf(x) !== i)) out.push('two elements have the id ' + id);
  for (const e of [...document.body.querySelectorAll('*')].filter(shown)) {
    if (e.matches('input, textarea, select, #stage')) continue;
    const c = getComputedStyle(e);
    if (c.display === 'inline' || e.querySelector(':scope > [inert]')) continue; // a scaled still
    if (c.overflowX !== 'visible' && e.scrollWidth > e.clientWidth + 2)
      out.push('cut off or scrolls sideways: ' + name(e));
    if (c.overflowY === 'hidden' && e.scrollHeight > e.clientHeight + 3)
      out.push('cut off at the bottom: ' + name(e));
  }
  for (const e of [...document.querySelectorAll('button, a, input, textarea, select')].filter(shown)) {
    e.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
    const top = document.elementFromPoint(x, y);
    if (!top) out.push('off screen: ' + name(e));
    else if (!e.contains(top)) out.push('covered: ' + name(e) + ' by ' + name(top));
  }
  return [...new Set(out)];
}"""

# A device drawn smaller than it is has small targets that say nothing about the design.
AXE = """tags => {
  const fit = document.querySelector('#fit');
  const small = !!fit && fit.getBoundingClientRect().width < fit.offsetWidth * 0.99;
  return axe.run(document, { runOnly: tags, rules: { 'target-size': { enabled: !small } } })
    .then(r => r.violations.map(v => v.id + ': ' + v.nodes[0].html.slice(0, 120)));
}"""


class Problems(dict):
    """Each problem once, with the places it was seen."""

    def add(self, what: str, where: str) -> None:
        self.setdefault(what, []).append(where)


def combinations(variants: list) -> list:
    """Every variant combination as {(group, option): pressed}."""
    # ponytail: the full product, fine for the few choices a review can hold; go pairwise past that
    axes = []
    for group in variants:
        options = [(group["id"], option) for option in group["options"]]
        if group["pick"] == "one":
            axes.append([{o: o == on for o in options} for on in options])
        else:
            axes += [[{o: False}, {o: True}] for o in options]
    return [{k: v for part in parts for k, v in part.items()} for parts in itertools.product(*axes)]


def label(combo: dict) -> str:
    return "+".join(option for (_, option), on in combo.items() if on) or "no variant"


class Board:
    def __init__(self, page, touch: bool):
        self.page, self.touch = page, touch

    def hit(self, locator) -> None:
        locator.tap() if self.touch else locator.click()

    def harness(self, action: str) -> None:
        self.hit(self.page.locator(f'[data-a="{action}"]').first)

    def pressed(self, group: str, option: str) -> bool:
        button = self.page.locator(f"#v-{group}-{option}")
        return button.get_attribute("aria-pressed") == "true"

    def choose(self, combo: dict) -> None:
        """Press the panel until it shows the combination."""
        exclusive = self.page.evaluate(
            "PROTOTYPE.variants.filter(g => g.pick === 'one').map(g => g.id)"
        )
        for (group, option), on in combo.items():
            # an exclusive option goes off when its sibling is pressed
            if self.pressed(group, option) != on and (on or group not in exclusive):
                self.hit(self.page.locator(f"#v-{group}-{option}"))
        for (group, option), on in combo.items():
            if self.pressed(group, option) != on:
                raise AssertionError(f"variant {group}/{option} does not switch")

    def swipe(self, target, dx: int) -> None:
        target.scroll_into_view_if_needed()
        box = target.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        if not self.touch:
            self.page.mouse.move(x, y)
            self.page.mouse.down()
            self.page.mouse.move(x + dx, y, steps=6)
            self.page.mouse.up()
            return
        # Timed a tenth of a second apart: Chrome takes an instant swipe for a fling and swallows the next tap.
        path = [("touchStart", 0)] + [("touchMove", dx * part / 6) for part in range(1, 7)]
        path += [("touchEnd", None)]
        cdp = self.page.context.new_cdp_session(self.page)
        for at, (kind, moved) in enumerate(path, start=-len(path)):
            points = [] if moved is None else [{"x": x + moved, "y": y}]
            touch = {"type": kind, "touchPoints": points, "timestamp": time.time() + at / 10}
            cdp.send("Input.dispatchTouchEvent", touch)
        cdp.detach()

    def scenario(self, index: int) -> None:
        """Do each step by hand: the page itself must tick it off."""
        self.harness(f"h-run:{index}")
        while True:
            step = self.page.evaluate("PROTOTYPE.step()")
            if step["at"] == step["of"]:
                return
            target = self.page.locator("#fit .aim")
            if target.count() != 1:
                raise AssertionError(f'step "{step["text"]}": its control is not on the screen')
            if step["do"] == "type":
                self.hit(target)
                target.press_sequentially(step["value"])
            elif step["do"] == "swipe":
                self.swipe(target, step["dx"])
            else:
                self.hit(target)
            try:
                self.page.wait_for_function(
                    "at => PROTOTYPE.step().at > at", arg=step["at"], timeout=STEP_MS
                )
            except Exception as error:
                raise AssertionError(f'step "{step["text"]}" does not tick off') from error


class Gate:
    def __init__(self, browser, url: str, axe: str, shots):
        self.browser, self.url, self.axe, self.shots = browser, url, axe, shots
        self.problems = Problems()
        self.ran = self.looked = 0
        page = self.open(SIZES[0])
        if not page.evaluate("!!window.PROTOTYPE"):
            sys.exit("the page has no window.PROTOTYPE: BOARD.md has the contract")
        self.devices = page.evaluate("PROTOTYPE.devices")
        self.combos = combinations(page.evaluate("PROTOTYPE.variants"))
        page.context.close()

    def open(self, size: tuple, touch: bool = False, scheme: str = "light"):
        page = self.browser.new_context(
            viewport={"width": size[0], "height": size[1]}, has_touch=touch, color_scheme=scheme
        ).new_page()
        page.set_default_timeout(STEP_MS)
        page.on("pageerror", lambda e: self.problems.add(f"page error: {e.message}", "script"))
        page.on("request", self.one_file)
        page.goto(self.url)
        return page

    def one_file(self, request) -> None:
        if not request.url.startswith(("data:", "blob:")) and request.url != self.url:
            self.problems.add(f"loads {request.url}, so it is not one file", "page")

    def attempt(self, where: str, do, *args) -> None:
        from playwright.sync_api import Error

        try:
            do(*args)
        except (AssertionError, Error) as error:
            self.problems.add(str(error).split("\n")[0], where)

    def walk(self, device: str, touch: bool) -> None:
        """Every combination by hand: the tiles, then the scenarios."""
        page = self.open(SIZES[-1] if touch else SIZES[0], touch)
        board, places = Board(page, touch), {}
        board.harness(f"h-device:{device}")
        for combo in self.combos:
            where = f"{device}, {label(combo)}"
            self.attempt(where, board.choose, combo)
            screens = page.evaluate("PROTOTYPE.screens()")
            self.attempt(where, self.stays_real, board, device, screens)
            for screen in screens:
                self.attempt(where, self.tile, board, device, screen, places, where)
                page.evaluate("id => PROTOTYPE.see(id)", screens[0]["id"])
            for index, name in enumerate(page.evaluate("PROTOTYPE.scenarios()")):
                self.attempt(f"{where}, scenario {name}", board.scenario, index)
                self.ran += 1
            # switch away from a screen a choice replaces, if there is one
            last = min(screens, key=lambda screen: screen["shared"])
            page.evaluate("id => PROTOTYPE.see(id)", last["id"])
        page.context.close()

    def stays_real(self, board, device: str, screens: list) -> None:
        shown = board.page.locator("#fit > *").get_attribute("id")
        if shown not in [f"{device}-{screen['id']}" for screen in screens]:
            raise AssertionError(f"switching a variant stays on {shown}, which the choice replaced")

    def tile(self, board, device: str, screen: dict, places: dict, where: str) -> None:
        name = f"{device}-{screen['id']}"
        board.harness("h-board")
        board.hit(board.page.locator(f"#tile-{name} .shot"))
        if board.page.locator(f"#fit > #{name}").count() != 1:
            raise AssertionError(f"the tile {screen['id']} opens another screen")
        now = board.page.evaluate(PLACES)
        if screen["shared"] and places.setdefault(screen["id"], now) != now:
            self.problems.add(
                f"shared screen {screen['id']}: a control moved, so a comment on it may detach",
                where,
            )

    def look(self, size: tuple, scheme: str) -> None:
        """Every screen and the board as drawn, each distinct drawing once."""
        page = self.open(size, scheme=scheme)
        page.evaluate(self.axe)
        board, seen = Board(page, False), set()
        for device, combo in itertools.product(self.devices, self.combos):
            board.harness(f"h-device:{device}")
            self.attempt(f"{device}, {label(combo)}", board.choose, combo)
            ids = [s["id"] for s in page.evaluate("PROTOTYPE.screens()")]
            for screen in [*ids, "board"]:
                page.evaluate("id => PROTOTYPE.see(id)", ids[0] if screen == "board" else screen)
                if screen == "board":
                    board.harness("h-board")
                drawn = (device, page.locator("#stage").inner_html())
                if drawn not in seen:
                    seen.add(drawn)
                    self.view(page, f"{device}-{screen}", label(combo), scheme, size[0])
            page.evaluate("id => PROTOTYPE.see(id)", ids[0])
        page.context.close()

    def view(self, page, name: str, variant: str, scheme: str, width: int) -> None:
        self.looked += 1
        where = f"{name}, {variant}, {scheme} {width}px"
        for problem in page.evaluate(LAYOUT):
            self.problems.add(problem, where)
        for problem in page.evaluate(AXE, WCAG):
            self.problems.add(f"axe {problem}", where)
        if self.shots:
            file = f"{name}-{variant.replace(' ', '-')}-{scheme}-{width}.png"
            page.screenshot(path=self.shots / file)


def check(url: str, shots) -> Gate:
    from playwright.sync_api import Error, sync_playwright  # here, so --help needs no browser

    axe = files("axe_playwright_python").joinpath("axe.min.js").read_text(encoding="utf-8")
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Error:  # no bundled Chromium of this build: the machine's own Chrome does
            browser = p.chromium.launch(channel="chrome")
        gate = Gate(browser, url, axe, shots)
        for device, about in gate.devices.items():
            gate.walk(device, about["touch"])
        for size, scheme in itertools.product(SIZES, ["light", "dark"]):
            gate.look(size, scheme)
        browser.close()
    return gate


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("page", type=Path)
    ap.add_argument("--shots", type=Path, help="folder for a screenshot of every rendered view")
    args = ap.parse_args()
    gate = check(args.page.resolve(strict=True).as_uri(), args.shots)
    problems = gate.problems
    for what, where in problems.items():
        print(f"FAIL {what} [{where[0]}{f' and {len(where) - 1} more' if where[1:] else ''}]")
    ran = f"{len(gate.combos)} variant combinations, {gate.ran} scenario runs, {gate.looked} views"
    print(f"{'FAIL' if problems else 'PASS'}: {ran}, {len(problems)} problems")
    print("Pixels not visually inspected: this check does not judge how the page looks.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
