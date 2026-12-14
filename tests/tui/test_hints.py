"""A question's hints never wrap: each line of a question stays one row, whatever the width.

A wrapped hint pushed the choices under it down a row, so a click landed on the choice above the one
drawn there. A hint that doesn't fit is cut short, or left out when too little of it would show.
"""

import asyncio

from rich.text import Text

import scenarios
from comfyui_sandbox.tui.home.picker import HomePrompt
from comfyui_sandbox.tui.home.prompts import MIN_HINT_ROOM, with_hint
from comfyui_sandbox.tui.measure import text_lines


def test_a_hint_that_fits_is_shown_whole() -> None:
    line = with_hint(Text("▶ Start"), "opens its own run window", 80)

    assert line.plain == "▶ Start  opens its own run window"


def test_a_hint_too_long_for_the_line_is_cut_to_the_width_with_an_ellipsis() -> None:
    line = with_hint(Text("▶ Start"), "opens its own run window, then comes back here", 30)

    assert line.cell_len <= 30
    assert line.plain.startswith("▶ Start  opens its own run")
    assert line.plain.endswith("…")


def test_the_ellipsis_never_follows_a_space() -> None:
    # Cut where a word ends, it reads "comes back…", not "comes back …".
    line = with_hint(Text("x"), "comes back here", len("x  comes back") + 2)

    assert line.plain == "x  comes back…"


def test_a_hint_with_too_little_room_is_left_out() -> None:
    label = "x" * 20

    assert with_hint(Text(label), "a hint here", 20 + MIN_HINT_ROOM - 1).plain == label
    assert with_hint(Text(label), "a hint here", 20 + MIN_HINT_ROOM).plain == label + "  a hint here"


def test_a_line_with_a_hint_never_wraps() -> None:
    line = with_hint(Text("a question that is long"), "and a hint", None)

    assert text_lines(line, 12) == ["a question …"]


def test_every_action_stays_one_row_in_a_narrow_window_so_a_click_picks_the_one_under_it() -> None:
    async def scenario() -> None:
        app = scenarios.home_app()
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.5)
            prompt = app.query_one(HomePrompt)
            actions = range(len(prompt.sandboxes), len(prompt.choices))
            # The pointer on each action in turn, so each one's hint is shown.
            for k in actions:
                prompt.index = k
                for line in (prompt.question(), *(prompt.choice_line(j) for j in actions)):
                    assert len(text_lines(line, app.cols())) == 1, line.plain

    asyncio.run(scenario())
