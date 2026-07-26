"""Title matching is load-bearing: get it wrong and a game silently splits in
two, each half carrying half the playtime and no completion estimate."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playrate.model import (
    Library, PlaySession, best_match, canonical, looks_like_trial,
)


def test_canonical_ignores_trademark_glyphs_and_case():
    # Regression: NFKD is a *compatibility* decomposition and rewrites "™" as
    # the letters "TM". Normalising before stripping the glyph produced
    # "street-fightertm-6", splitting Steam's copy of the game from
    # Backloggd's and halving the playtime on both.
    assert canonical("Street Fighter™ 6") == canonical("Street Fighter 6")
    assert "tm" not in canonical("Street Fighter™ 6")
    assert canonical("Pokémon Red") == canonical("Pokemon Red")
    assert canonical("FINAL FANTASY VII REMAKE INTERGRADE") == \
           canonical("Final Fantasy VII Remake Intergrade")


def test_canonical_folds_roman_numerals():
    # HowLongToBeat files this under roman numerals, Steam under digits.
    assert canonical("Final Fantasy VII") == canonical("Final Fantasy 7")
    assert canonical("Baldur's Gate III") == canonical("Baldurs Gate 3")


def test_canonical_drops_edition_noise():
    assert canonical("Skyrim Special Edition") == canonical("Skyrim")
    assert canonical("Tomb Raider: Game of the Year Edition") == \
           canonical("Tomb Raider")


def test_canonical_keeps_genuinely_different_games_apart():
    assert canonical("Portal") != canonical("Portal 2")
    assert canonical("Hollow Knight") != canonical("Hollow Knight Silksong")


def test_trial_builds_join_their_parent_game():
    # A playtest is a separate Steam app but the same game for analysis.
    assert canonical("Avatar Legends: The Fighting Game Playtest") == \
           canonical("Avatar Legends: The Fighting Game")
    assert looks_like_trial("Some Game Playtest")
    assert not looks_like_trial("Playtest Simulator 2000")


def test_merging_a_playtest_does_not_mark_the_real_game_as_a_trial():
    """Regression: the parent game vanished from every list.

    The playtest merges onto the same canonical key, and because `upsert`
    never overwrites a set value, `is_trial=True` stuck to the real game and
    filtered it out of the in-progress list.
    """
    lib = Library()
    key = canonical("Avatar Legends: The Fighting Game")
    lib.upsert(key, "Avatar Legends: The Fighting Game Playtest", "steam",
               is_trial=True, minutes_played=739)
    lib.upsert(key, "Avatar Legends: The Fighting Game", "backloggd",
               is_trial=False, status="playing")
    assert lib.get(key).is_trial is False
    assert lib.get(key).status == "playing"


def test_best_match_rejects_a_near_miss():
    candidates = ["Hollow Knight: Silksong", "Hollow Knight"]
    assert best_match("Hollow Knight", candidates) == "Hollow Knight"
    # Nothing close enough should return None rather than the least-bad guess,
    # because a wrong completion time poisons every forecast downstream.
    assert best_match("Hollow Knight", ["Celeste", "Dead Cells"]) is None


def test_dedupe_prefers_backloggd_but_keeps_the_larger_playtime():
    lib = Library()
    lib.add_session(PlaySession(key="g", date="2026-07-01", minutes=60,
                                source="steamlog", note="from the queue"))
    lib.add_session(PlaySession(key="g", date="2026-07-01", minutes=90,
                                source="backloggd"))
    lib.dedupe_sessions()
    assert len(lib.sessions) == 1
    assert lib.sessions[0].source == "backloggd"
    assert lib.sessions[0].minutes == 90
    assert lib.sessions[0].note == "from the queue"


def test_dedupe_leaves_separate_days_alone():
    lib = Library()
    lib.add_session(PlaySession(key="g", date="2026-07-01", minutes=60, source="steamlog"))
    lib.add_session(PlaySession(key="g", date="2026-07-02", minutes=60, source="steamlog"))
    lib.dedupe_sessions()
    assert len(lib.sessions) == 2


def test_upsert_does_not_let_a_later_source_clobber_a_known_value():
    lib = Library()
    lib.upsert("g", "Game", "steam", minutes_played=600, steam_appid=1)
    lib.upsert("g", "Game", "backloggd", minutes_played=1, rating=4.0)
    game = lib.get("g")
    assert game.minutes_played == 600
    assert game.rating == 4.0
    assert game.sources == ["steam", "backloggd"]


def test_backfill_uses_session_totals_when_steam_knows_nothing():
    # A console game never touches Steam, so the journal is the only record.
    lib = Library()
    lib.upsert("g", "Game", "backloggd")
    lib.add_session(PlaySession(key="g", date="2026-06-01", minutes=120, source="backloggd"))
    lib.add_session(PlaySession(key="g", date="2026-06-03", minutes=60, source="backloggd"))
    lib.backfill_from_sessions()
    game = lib.get("g")
    assert game.minutes_played == 180
    assert game.first_played == "2026-06-01"
    assert game.last_played == "2026-06-03"
