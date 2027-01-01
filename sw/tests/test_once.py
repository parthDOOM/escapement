"""scripts/once.py: a numbered command takes effect once while copies of the program stop and are replaced. And its judge
sees a command that was done twice, also when the value at the end is the right one."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import once as O  # noqa: E402


def test_the_session_and_what_is_counted():
    peer, changed = O.play(O.image())
    assert not O.judge(O.SESSION, peer, changed)
    assert len(peer.requests) == 7 and [r[1] for r in peer.results] == [1, 2, 1, 1, 1, 1]      # one answer was not heard
    assert changed == [(1, 41), (2, 42), (3, 43)]


@pytest.mark.parametrize("name, at_the_end", list(zip(O.PLANTED, (44, 43))))
def test_a_command_done_twice_is_seen(name, at_the_end):
    peer, changed = O.play(O.image(O.PLANTED[name]))
    wrong = O.judge(O.SESSION, peer, changed)
    assert changed[-1] == (3, at_the_end) and "command 2 was done 2 times" in wrong


def test_the_judge_sees_what_the_answers_do_not_show():
    """A silent second change, one left out, and an order of their own, with every answer as it should be."""
    peer, changed = O.play(O.image())
    for spoilt in (changed + [(3, 44)], changed[:1] + changed[2:], [changed[1], changed[0], changed[2]], []):
        assert O.judge(O.SESSION, peer, spoilt)
    peer.results.pop()
    assert O.judge(O.SESSION, peer, changed) == ["request 6 (0) was never answered"]


def pair(source, stop=None, ticks=6000):
    """Two requests of the session, the understudy driving and stopped at `stop`: the peer, and the log of the tape."""
    peer = O.Peer(O.SESSION[:2])
    m = O.T.Machine(O.T.understudy(O.image(source)), board=O.Board(peer, pullups=0b11, record=False), record=False)
    m.log_tape, m.driver[0] = True, 1
    if stop is not None:
        m.run(stop, stop_when_idle=False)
        m.host_ctx_stop(2)
    m.run(ticks - m.now, stop_when_idle=False)
    return peer, m.tape_log


def test_the_store_has_to_be_made_twice():
    """Made once, a stop of the understudy on its tick takes the command, and the answer says all the same that it was
    done. Made twice, no stop around it shows."""
    once = O.SOURCE.replace("    MOVI  r2, 0\n    STT   r5, r3, 0\n", "    MOVI  r2, 0\n", 1)
    assert once != O.SOURCE
    at = pair(once)[1][0][0]
    peer, log = pair(once, at)
    assert peer.results[0] == (1, 1, 1, 41) and O.effects(log)[:1] != [(1, 41)]
    assert O.effects(pair(once, at - 1)[1])[0] == O.effects(pair(once, at + 1)[1])[0] == (1, 41)
    for driver in (0, 1):
        r = O.every_tick((driver, at - 60, at + 60))
        assert (r["stops"], r["bad"]) == (120, 0)


def test_one_copy_started_again_is_repeated_and_not_done_twice():
    at, sent, wrong = O.alone(2000)                  # inside the answer to the first command
    assert sent == 8 and not wrong


def test_one_stop_shown_beside_the_same_one_without_a_second_copy():
    """Inside the answer to command 1, which is done by then: one copy never answers, and a pair goes on to the end, on the
    ticks of a run without the stop."""
    lines = []
    assert O.one_stop(2000, lines.append)
    one, pair = lines[:3], lines[3:-1]
    assert "no answer" in one[1] and one[2] == "  changes on the tape: command 1 to 41; request 1 (1) was never answered"
    asked = [t for t, _ in O.play(O.T.understudy(O.image()))[0].requests]
    assert all(str(t) in "".join(pair) for t in asked) and len(pair) == 8 and pair[-1].endswith("each command done once")
    assert lines[-1].endswith("refused, command 2 was done 2 times")
    assert not O.one_stop(23_000, lines.append)      # after the session: nothing to see, and it says so


def test_another_build_under_traffic():
    r = O.replaced(1)
    assert r["new_one_drove"] and not r["wrong"] and r["answers"] == r["answers_before_the_stop"] + 8
