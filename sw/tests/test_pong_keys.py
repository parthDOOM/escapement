"""sw/eschost/pong_keys.py without its window: which buttons the keys press, and the model that --sim plays, from the title
through a game to the winner's screen and back."""

from __future__ import annotations

import json

import pytest

from escasm import Image
from eschost.pong_keys import BTNS, ESC, L_DN, L_UP, R_DN, R_UP, Keys, Sim, bundle


def held(two, *names):
    k = Keys()
    k.two = two
    for n in names:
        k.press(n)
    return k.buttons()


@pytest.mark.parametrize("two,names,want", [
    (False, ["w"], L_UP), (False, ["Up"], L_UP), (False, ["s"], L_DN), (False, ["Down"], L_DN), (False, ["Escape"], ESC),
    (True, ["w"], L_UP), (True, ["Up"], R_UP), (True, ["s"], L_DN), (True, ["Down"], R_DN), (True, ["w", "Down"], L_UP | R_DN),
    (False, ["space"], L_UP), (True, ["space"], L_UP), (False, ["w", "s"], L_UP), (True, ["Up", "Down"], R_UP), (False, [], 0)])
def test_the_keys_press_the_buttons_the_help_names(two, names, want):
    assert held(two, *names) == want


def test_one_and_two_choose_the_players_and_start():
    k = Keys()
    k.press("2")
    assert k.two and k.buttons() & BTNS
    k.release("2")
    assert k.two and k.buttons() == 0
    k.press("1")
    assert not k.two and k.buttons() & BTNS


def test_a_key_whose_name_changes_while_held_is_let_go():
    k = Keys()
    k.press("at", 50)                                # Shift and 2, and Shift let go first
    k.release("2", 50)
    assert k.buttons() == 0
    k.press("w", 25)
    k.clear()                                        # the window lost the focus
    assert k.buttons() == 0


def steps(sim, b, until, most):
    for n in range(most):
        if sim.state == until:
            return n
        sim.step(b)
    raise AssertionError(f"still {sim.state} after {most} steps")


def test_a_game_from_the_title_to_the_winner_and_back():
    sim = Sim()
    for _ in range(5):
        sim.step(L_UP)                               # held over from before: no start
    assert sim.state == "title"
    sim.step(0)
    sim.step(L_UP)
    assert sim.state == "count" and steps(sim, 0, "game", 1000) == 4 * sim.COUNT
    steps(sim, L_UP, "won", 200_000)                 # the left paddle kept at the top loses to the chip
    assert steps(sim, 0, "title", 1000) == sim.SHOW


@pytest.mark.parametrize("state", ["count", "game"])
def test_escape_goes_back_to_the_title(state):
    sim = Sim()
    sim.step(0)
    sim.step(R_UP)
    steps(sim, 0, state, 1000)
    assert steps(sim, ESC, "title", 3) <= 2


def test_the_bundle_is_a_loadable_image_of_four_pages(tmp_path):
    bundle(tmp_path / "p.json")
    im = Image.from_json((tmp_path / "p.json").read_text())
    assert len(im.words) == 1024 and im.ctx_page == [0, 1, 2, 3] and all(im.ctx_enable)
    assert "symbols" not in json.loads((tmp_path / "p.json").read_text())
