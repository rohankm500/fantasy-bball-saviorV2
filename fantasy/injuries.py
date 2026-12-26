"""How likely a player is to play on a given day.

ESPN's injury news gives a status, a guess at the return date, and sometimes a word like
"probable". The percentages here are starting guesses. track_record/ checks them against what
really happens, so they can be corrected.
"""
from __future__ import annotations

import datetime as dt
import re

OUT = {"OUT", "INJURY_RESERVE", "SUSPENSION"}
WORDS = {"probable": 0.90, "questionable": 0.50, "doubtful": 0.15}
DAY_TO_DAY = 0.60        # no better word in the news
JUST_BACK = 0.60         # the day ESPN expects them back, and the day after
FIRST_WEEK = 0.80        # the rest of the first week back
COUNTS_AS_OUT = 0.50     # below this, teammates are projected as if the player sits


def news_word(comment: str) -> str:
    """The last of probable, questionable or doubtful in the news: "from doubtful to
    questionable" means questionable."""
    found = re.findall("|".join(WORDS), (comment or "").lower())
    return found[-1] if found else ""


def chance(status: str, word: str, returns: dt.date | None, date: dt.date,
           today: dt.date) -> float:
    if status not in OUT and status != "DAY_TO_DAY":
        return 1.0
    if returns and date < returns:
        return 0.0
    if status in OUT:
        if not returns or date <= today:
            return 0.0
        first = JUST_BACK
    else:
        first = WORDS.get(word, DAY_TO_DAY)
    days = (date - max(returns or today, today)).days
    return first if days <= 1 else max(first, FIRST_WEEK) if days <= 7 else 1.0
