"""Auto-triage: suggest a category and priority from a ticket's text.

This is a transparent, rule-based classifier (keyword scoring), not a
machine-learning model. That is deliberate:
  * it is free to run and needs no API key or training data,
  * every suggestion can be explained ("matched: password, locked"),
  * a technician always confirms or overrides it.

It also shows the core idea behind text classification: turn text into
features (keyword hits), score each class, pick the highest score.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Checked in this order, so Security wins a tie (it's the riskiest to miss).
CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "Security": ["phishing", "suspicious", "virus", "malware", "ransomware", "hacked",
                 "breach", "scam", "spoofed", "fake invoice"],
    "Access": ["password", "locked out", "locked", "login", "log in", "sign in", "reset",
               "mfa", "authenticator", "permission", "access", "account"],
    "Email": ["email", "outlook", "inbox", "mailbox", "calendar", "distribution list",
              "attachment", "shared mailbox"],
    "Network": ["wifi", "wi-fi", "vpn", "internet", "network", "connection", "offline",
                "disconnect"],
    "Hardware": ["laptop", "screen", "keyboard", "mouse", "battery", "monitor", "printer",
                 "dock", "charger", "broken", "cracked", "headset"],
    "Software": ["install", "update", "crash", "error", "license", "excel", "application",
                 "software", "freezing", "freezes", "won't open"],
}

CRITICAL_WORDS = ["outage", "everyone", "entire office", "whole team", "all users",
                  "ransomware", "breach", "cannot work", "can't work", "is down", "went down"]
HIGH_WORDS = ["urgent", "asap", "locked out", "phishing", "deadline", "client meeting",
              "not working", "hacked"]
LOW_WORDS = ["request", "when you can", "no rush", "question", "new monitor", "nice to have"]


@dataclass
class TriageResult:
    category: str | None            # None = no keywords matched; a human must choose
    priority: str
    confidence: float               # 0 to 1: share of keyword hits for the winning category
    matched: list[str] = field(default_factory=list)

    @property
    def needs_review(self) -> bool:
        return self.category is None or self.confidence < 0.6


def _hits(text: str, words: list[str]) -> list[str]:
    return [w for w in words if re.search(r"\b" + re.escape(w) + r"\b", text)]


def suggest(subject: str, description: str = "") -> TriageResult:
    text = f"{subject} {description}".lower()

    scores = {cat: _hits(text, words) for cat, words in CATEGORY_KEYWORDS.items()}
    total = sum(len(h) for h in scores.values())
    if total == 0:
        category, confidence, matched = None, 0.0, []
    else:
        # max() keeps the first category on ties, so dict order sets tie-break priority.
        category = max(scores, key=lambda c: len(scores[c]))
        matched = scores[category]
        confidence = round(len(matched) / total, 2)

    if _hits(text, CRITICAL_WORDS):
        priority = "Critical"
    elif _hits(text, HIGH_WORDS) or category == "Security":
        priority = "High"
    elif _hits(text, LOW_WORDS):
        priority = "Low"
    else:
        priority = "Medium"

    return TriageResult(category, priority, confidence, matched)
