from backend.app import safety
from backend.app.models import Activity


def act(name, category, height=None, months=None):
    return Activity(name=name, category=category, altitude_m=height, open_months=months)


def safe(acts, state="Himachal Pradesh", month=1):
    safety.mark(acts, state, month)
    return [a.name for a in acts if a.season_ok]


def test_known_open_months_decide():
    acts = [act("Summer pass", "nature", 3900, [6, 7, 8, 9]), act("All year monastery", "sightseeing", 3600, list(range(1, 13)))]
    assert safe(acts) == ["All year monastery"]


def test_unknown_winter_access_high_up_is_left_out():
    acts = [act("Lake", "nature", 4200), act("High cafe", "food", 3600), act("Valley temple", "sightseeing", 1200),
            act("Unknown height", "nature")]
    assert safe(acts) == ["Valley temple"]
    assert [a.difficulty for a in acts] == ["moderate", "easy", "easy", "moderate"]


def test_closed_season_beats_open_months():
    assert safe([act("Trek", "trek", 1800, list(range(1, 13)))]) == []


def test_summer_and_plains_are_not_touched():
    assert safe([act("Lake", "nature", 4200), act("Unknown height", "nature")], month=6) == ["Lake", "Unknown height"]
    assert safe([act("Fort", "sightseeing")], state="Rajasthan") == ["Fort"]


def curated(name, lat, lon, state, month, height=None):
    """A curated activity (data/signature_activities.yaml) after the season check, as the app sees it."""
    from mcp_servers.common.geocode import Place
    from mcp_servers.geo.logic import signature_activities
    a = next(a for a in signature_activities(Place("x", lat, lon, state, "IN")) if a.name.startswith(name))
    a.altitude_m = height
    safety.mark([a], state, month)
    return a


def test_a_month_that_is_only_not_ideal_is_not_closed():
    camel = curated("Camel safari", 26.83, 70.51, "Rajasthan", 4)
    assert camel.season_ok and "Best: " in camel.season_note
    assert curated("Tandem paragliding", 32.04, 76.72, "Himachal Pradesh", 6).season_ok


def test_months_it_really_does_not_run_stay_closed():
    for name, lat, lon, state, month in [("Tandem paragliding", 32.04, 76.72, "Himachal Pradesh", 8),
                                         ("White-water rafting on the Ganga", 30.1, 78.3, "Uttarakhand", 7),
                                         ("Skiing", 30.53, 79.56, "Uttarakhand", 5), ("Tiger safari", 26.0, 76.5, "Rajasthan", 8)]:
        assert not curated(name, lat, lon, state, month).season_ok, name


def test_mountain_winter_stays_strict_for_curated_activities():
    for month in (12, 1, 2):
        assert not curated("Tandem paragliding", 32.04, 76.72, "Himachal Pradesh", month, 1400).season_ok
        assert not curated("Paragliding at Solang", 32.31, 77.15, "Himachal Pradesh", month, 2500).season_ok
    assert curated("Gulmarg Gondola", 34.05, 74.38, "Jammu and Kashmir", 1, 2650).season_ok  # known to run in the snow


def test_no_known_months_means_the_height_rules_apply(monkeypatch):
    from mcp_servers.geo import logic
    monkeypatch.setattr(logic, "load_yaml", lambda _: [{"name": "High lake", "category": "nature", "at": [32.2, 77.2]}])
    assert not curated("High lake", 32.2, 77.2, "Himachal Pradesh", 1, 4200).season_ok
    assert curated("High lake", 32.2, 77.2, "Himachal Pradesh", 6, 4200).season_ok
