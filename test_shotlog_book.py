"""The shot log: what the camera adds, what the operator corrects, and what follows from it."""

import pytest

from shotlog.book import Book

PAIR = [dict(name="Ana", shirt="red"), dict(name="Ben", shirt="blue")]
FOUR = [dict(name="Ana", shirt="red"), dict(name="Ben", shirt="blue"), dict(name="Cy", shirt="red"), dict(name="Di", shirt="blue")]


@pytest.fixture
def book(tmp_path):
    b = Book(tmp_path / "log.db")
    yield b
    b.close()


def new(book, players=PAIR, **more):
    return book.start(dict(players=players, race=3, **more))


def camera(book, m, player=0, pots=(), t=None, why="", **facts):
    n = len(book.view(m)["shots"])
    call = dict(player=player, team=None, score=0.9 if player is not None else 0, why=why)
    return book.add_camera(m, dict(time=float(n * 30 if t is None else t), duration=2.0, seconds=11.0, pots=list(pots),
                                   pocket_entries={f"{p}_ball": ["top_left", 5.0] for p in pots}, **facts), call)


def last(book, m):
    return book.view(m)["shots"][-1]


def test_a_camera_shot_is_logged_with_its_details(book):
    m = new(book)
    camera(book, m, 0, [1], first=1, is_break=True)
    s = last(book, m)
    assert (s["name"], s["result"], s["pots"], s["rack"], s["break"], s["check"]) == (
        "Ana", "pot", [dict(ball=1, pocket="top_left")], 1, True, [])
    assert s["duration"] == 2.0 and s["thinking"] == 11.0 and s["source"] == "camera"


def test_an_unknown_player_waits_and_is_only_a_suggestion(book):
    m = new(book)
    camera(book, m, 0)
    camera(book, m, None, why="Two players were aiming")
    s = last(book, m)
    assert s["player"] is None and s["suggested"] == 1
    assert s["check"] == ["Who played? Two players were aiming"]
    stats = book.view(m)["stats"]
    assert [p["shots"] for p in stats] == [1, 0]  # nobody gets the unknown shot


def test_the_operator_names_the_player_and_the_statistics_follow(book):
    m = new(book)
    camera(book, m, None, [2])
    book.edit(last(book, m)["id"], dict(player=1))
    s = last(book, m)
    assert (s["name"], s["check"], s["by"]) == ("Ben", [], "operator")
    assert book.view(m)["stats"][1]["balls"] == 1


def test_a_player_out_of_turn_is_kept_but_checked(book):
    m = new(book)
    camera(book, m, 0)  # a miss, so Ben is next
    camera(book, m, 0)
    s = last(book, m)
    assert s["player"] == 0 and s["check"] == ["Ben was expected to play"]
    camera(book, m, 1)
    assert last(book, m)["check"] == []  # the order follows the player who really played


def test_scratch_is_a_foul_and_passes_the_turn(book):
    m = new(book)
    camera(book, m, 0, [3], scratch=True)
    v = book.view(m)
    assert v["shots"][0]["result"] == "foul" and v["shots"][0]["foul"] == "Scratch" and v["next"] == 1
    assert v["remaining"] == [1, 2, 4, 5, 6, 7, 8, 9]


def test_nine_wins_the_rack_and_the_next_rack_starts_full(book):
    m = new(book, transitions="auto")
    camera(book, m, 0, [9], first=1)
    v = book.view(m)
    assert v["score"] == [1, 0] and v["rack"] == 2 and v["remaining"] == list(range(1, 10)) and v["breaking"]


def test_nine_on_a_foul_comes_back_and_wins_nothing(book):
    m = new(book)
    camera(book, m, 0, [9], scratch=True)
    v = book.view(m)
    assert v["score"] == [0, 0] and 9 in v["remaining"] and v["rack"] == 1


def test_a_doubtful_winning_shot_does_not_count_until_checked(book):
    m = new(book, transitions="auto")
    camera(book, m, None, [9])
    v = book.view(m)
    assert v["score"] == [0, 0] and v["waiting_racks"] == [1] and v["rack"] == 2
    book.edit(v["shots"][0]["id"], dict(player=0))
    assert book.view(m)["score"] == [1, 0]


def test_correcting_an_old_shot_recalculates_everything_after_it(book):
    m = new(book)
    camera(book, m, 0, [9], first=1)
    camera(book, m, 0, [1], first=1)
    book.edit(book.view(m)["shots"][0]["id"], dict(pots=[]))
    v = book.view(m)
    assert v["score"] == [0, 0] and [s["rack"] for s in v["shots"]] == [1, 1] and v["shots"][1]["break"] is False


def test_camera_doubts_become_plain_questions(book):
    m = new(book)
    camera(book, m, 0, [4], first=5, edge=[6], lost=[7], unsure_yellow="dim")
    asks = " | ".join(last(book, m)["check"])
    for part in ("5 was hit first", "6 is at the edge", "7 disappeared", "1 or the 9"):
        assert part in asks
    book.edit(last(book, m)["id"], dict(checked=True))
    assert last(book, m)["check"] == []


def test_a_ball_that_was_already_down_is_questioned(book):
    m = new(book)
    camera(book, m, 0, [1])
    camera(book, m, 0, [1])
    assert "The 1 was already down" in last(book, m)["check"]


def test_a_ball_seen_again_reopens_the_shot_that_potted_it(book):
    m = new(book)
    camera(book, m, 0, [2])
    camera(book, m, 0)
    book.seen_again(m, 2)
    assert "The 2 is still on the table" in book.view(m)["shots"][0]["check"]


def test_teammates_in_one_shirt_are_not_guessed(book):
    m = new(book, FOUR)
    book.add_camera(m, dict(time=1.0, pots=[]), dict(player=None, team=0, score=0.9, why="Ana and Cy wear the same shirt"))
    s = last(book, m)
    assert s["player"] is None and s["team"] == 0 and s["suggested"] == 0


def test_partners_alternate_turns_or_shots(book):
    m = new(book, FOUR, first=0)
    order = []
    for player, pots in ((0, [1]), (0, []), (1, []), (2, [])):
        order.append(book.view(m)["next"])
        camera(book, m, player, pots)
    assert order + [book.view(m)["next"]] == [0, 0, 1, 2, 3]
    m = new(book, FOUR, order="shots")
    camera(book, m, 0, [1])
    assert book.view(m)["next"] == 2


def test_statistics_count_runs_fouls_and_the_pot_share(book):
    m = new(book)
    for player, pots, more in ((0, [1], {}), (0, [2, 3], {}), (0, [], {}), (1, [], {}), (0, [], dict(scratch=True))):
        camera(book, m, player, pots, **more)
    book.edit(book.view(m)["shots"][3]["id"], dict(result="safety"))
    ana, ben = book.view(m)["stats"]
    assert (ana["shots"], ana["balls"], ana["misses"], ana["fouls"], ana["best_run"], ana["pot_share"]) == (4, 3, 1, 1, 3, 67)
    assert (ben["safeties"], ben["misses"], ben["pot_share"]) == (1, 0, None)


def test_every_change_is_kept_and_can_be_undone(book):
    m = new(book)
    camera(book, m, 0, [1])
    shot = last(book, m)["id"]
    book.edit(shot, dict(player=1))
    book.edit(shot, dict(deleted=True))
    assert book.view(m)["shots"] == []
    book.undo(m)
    assert last(book, m)["name"] == "Ben"
    book.undo(m)
    s = last(book, m)
    assert s["name"] == "Ana" and s["by"] == "camera" and s["original"]["player"] == 0
    with pytest.raises(ValueError):
        book.undo(m)
    assert len(book.changes(m)) == 4  # two edits and two undos: nothing disappears


def test_a_missed_shot_can_be_added_between_two_others(book):
    m = new(book)
    camera(book, m, 0), camera(book, m, 0)
    first = book.view(m)["shots"][0]["id"]
    book.add_manual(m, dict(player=1, pots=[], after=first))
    assert [s["player"] for s in book.view(m)["shots"]] == [0, 1, 0]
    assert [s["n"] for s in book.view(m)["shots"]] == [1, 2, 3]
    assert not any(s["check"] for s in book.view(m)["shots"])


@pytest.mark.parametrize("bad", [dict(player=5), dict(pots=[dict(ball=12)]), dict(foul="Because"), dict(result="great"),
                                 dict(pots=[dict(ball=1), dict(ball=1)]), dict(rack=4), dict(pots=[dict(ball=1, pocket="roof")]), dict(player=True)])
def test_impossible_corrections_are_refused(book, bad):
    m = new(book)
    camera(book, m, 0)
    before = book.view(m)
    with pytest.raises(ValueError):
        book.edit(last(book, m)["id"], bad)
    assert book.view(m) == before


@pytest.mark.parametrize("players", [[], PAIR[:1], PAIR + PAIR[:1], [dict(name="")] * 2])
def test_a_match_needs_two_or_four_named_players(book, players):
    with pytest.raises(ValueError):
        new(book, players)


def test_the_match_ends_at_the_race(book):
    m = new(book, transitions="auto")
    for _ in range(3):
        camera(book, m, 1, [9], first=1)
    v = book.view(m)
    assert v["winner"] == 1 and v["score"] == [0, 3]


def test_the_log_is_still_there_after_a_restart(book, tmp_path):
    m = new(book)
    camera(book, m, 0, [1])
    again = Book(tmp_path / "log.db")
    assert again.view(m) == book.view(m) and again.matches()[0]["id"] == m
    again.close()


def test_the_table_export_is_safe_for_spreadsheets(book):
    m = new(book, [dict(name="=cmd()", shirt="red"), dict(name="Ben", shirt="blue")])
    camera(book, m, 0, [1])
    text = book.csv(m)
    assert "'=cmd()" in text and text.splitlines()[0].startswith("Shot,Rack,Time,Player")


def test_the_camera_and_the_page_can_read_at_the_same_time(book):
    from concurrent.futures import ThreadPoolExecutor

    m = new(book)
    camera(book, m, 0, [1])

    def read(k):
        for _ in range(400):
            book.setup(m) if k % 2 else book.view(m)
        return True

    with ThreadPoolExecutor(6) as pool:
        assert all(pool.map(read, range(6)))


def test_estimates_follow_the_break_pots_misses_and_corrections(book):
    m = new(book, first=0)
    camera(book, m, None, [1])
    assert book.view(m)["next"] == 0
    camera(book, m, None, [2], who={"lean": 0})
    assert last(book, m)["estimate_reason"] == "successful break + camera evidence"
    camera(book, m, None)
    miss = last(book, m)
    assert miss["suggested"] == 0 and miss["estimate_reason"] == "previous pot"
    camera(book, m, None, [3])
    assert last(book, m)["suggested"] == 1 and book.view(m)["next"] == 1
    book.edit(miss["id"], {"pots": [{"ball": 4, "pocket": None}]})
    assert last(book, m)["suggested"] == 0
    assert book.view(m)["unknown_shots"] == 4


def test_dry_break_and_scratch_pass_turn(book):
    m = new(book, first=0)
    camera(book, m, 0)
    camera(book, m, None, [1], scratch=True)
    assert last(book, m)["estimate_reason"] == "dry break"
    assert last(book, m)["suggested"] == 1 and book.view(m)["next"] == 0
