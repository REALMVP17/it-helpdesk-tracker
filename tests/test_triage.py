"""Tests for the keyword auto-triage."""

import pytest

from helpdesk import triage


@pytest.mark.parametrize("subject,desc,category,priority", [
    ("Locked out of my account", "Typed my password wrong", "Access", "High"),
    ("Password reset", "My password expired", "Access", "Medium"),
    ("Clicked a phishing link", "Got a suspicious email", "Security", "High"),
    ("Internet is down", "Nobody on the floor can connect, we cannot work", "Network", "Critical"),
    ("Need a new monitor", "Second monitor request, no rush", "Hardware", "Low"),
    ("Excel crashes", "Excel freezes when I open the report", "Software", "Medium"),
    ("Shared mailbox missing", "It disappeared from my inbox", "Email", "Medium"),
])
def test_suggestions(subject, desc, category, priority):
    result = triage.suggest(subject, desc)
    assert (result.category, result.priority) == (category, priority)


def test_security_wins_a_tie():
    # "virus" (Security) and "laptop" (Hardware) score one hit each.
    assert triage.suggest("Possible virus on my laptop").category == "Security"


def test_security_is_at_least_high_priority():
    assert triage.suggest("Suspicious attachment").priority in ("High", "Critical")


def test_no_keywords_means_human_review():
    result = triage.suggest("Hello", "Can someone call me back?")
    assert result.category is None and result.needs_review and result.matched == []


def test_whole_words_only():
    # "dock" must not match inside "docket", "mfa" not inside "comfortable".
    assert triage.suggest("Court docket question", "Feeling comfortable").category is None


def test_confidence_reflects_mixed_signals():
    clear = triage.suggest("VPN connection drops", "wifi and internet are fine otherwise")
    mixed = triage.suggest("VPN password", "vpn login keeps failing")
    assert clear.confidence == 1.0
    assert mixed.confidence < 1.0
