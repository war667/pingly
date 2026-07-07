import json
import logging
import os
import random
from datetime import datetime
from pathlib import Path

log = logging.getLogger("pingly.variety")

SENTINEL = "__variety__"

SEED_POOL = [
    "Yay! It's 6:23! The special J minute of the day. Love you Baby Beaks! 😘",
    "6:23! The best minute of the day because it's yours, Baby Beaks. 💛",
    "Beep beep — it's 6:23! Sending love your way, Baby Beaks. 😘",
    "It's 6:23 again — the J minute. Hope your day was beautiful, Baby Beaks. 💛",
    "6:23! That magic J moment. Thinking of you, Baby Beaks. 😘",
    "Right on time — 6:23! Love you tons, Baby Beaks. 🥰",
    "The J minute strikes again — 6:23! Love you forever, Baby Beaks. 💛",
    "It's 6:23 and somewhere out there I'm smiling thinking of you, Baby Beaks. 😘",
]

EXPANDED_POOL = [
    "Good evening, Baby Beaks. I was thinking about you and wanted you to know you're my favorite person.",
    "Hey love — hope today was kind to you. You deserve only good days.",
    "Sending you a 6:23 reminder that I'm crazy about you.",
    "Just checking in from my heart to yours. I love you.",
    "You make everything better just by existing. That's it. That's the message.",
    "Thinking of you at 6:23, like I think about you at every other minute too.",
    "Hi Baby Beaks. You're beautiful. Carry on.",
    "No big reason, just love you a lot and wanted to say so.",
    "You are the best thing that ever happened to me. Fact. Verified. Non-negotiable.",
    "Evening check-in: still obsessed with you. Status unchanged.",
    "If today was tough, I've got you. If it was great, I want to hear about it.",
    "Just a little 6:23 love note from your person to yours.",
    "6:23 and I just wanted you to know I picked you today, same as every day. 💛",
    "Hey Baby Beaks. You crossed my mind today. And yesterday. And the day before that.",
    "It's 6:23 somewhere — wait, it's 6:23 everywhere right now. And I'm thinking of you. 😘",
    "Daily reminder: you are deeply, embarrassingly loved. Carry on.",
    "6:23! The minute I get to tell you again that you're my person. 🥰",
    "Not a lot to report — just love you. Same as yesterday. Same as tomorrow.",
    "Hi. You're my favorite. That's all. Have a great night. 💛",
    "6:23 check-in: I'm still yours. Everything's good here.",
    "6:23! Made it to another one. Hope your day was exactly what you needed.",
    "Just a 6:23 ping from someone who thinks about you way too much. 💛",
    "Today's forecast: 100% chance I love you. No change expected.",
    "No agenda. No updates. Just love you and wanted to say it.",
    "You make ordinary days feel special, Baby Beaks. Even the rough ones.",
    "Hey you. Yeah, you. You're amazing and I love you. That's the whole message.",
]

# Special-day overrides — keyed MM-DD. These do NOT consume rotation state.
SPECIAL_DAYS = {
    "02-14": "Happy Valentine's Day, Baby Beaks! 6:23 PM and my heart is all yours. 💕",
    "12-25": "Merry Christmas, Baby Beaks! 6:23 and wishing you all the magic of today. 🎄",
    "01-01": "Happy New Year, Baby Beaks! Here's to another year of 6:23 PMs with you. 💛",
    "06-23": "Happy birthday, Baby Beaks! Today is your day — and every 6:23 is for you. 🎂 Love you so much. 😘",
    "09-23": "Happy anniversary, Baby Beaks! 6:23 PM and I'd marry you all over again. 💛",
}


def _state_path(db_path: str) -> Path:
    return Path(db_path).with_name("rotation-state.json")


def _load_state(path: Path) -> dict:
    if path.exists():
        try:
            with open(path) as f:
                return json.load(f)
        except Exception:
            log.warning("Could not read %s; resetting rotation state.", path)
    return {"phase": 1, "remaining": [], "used": []}


def _save_state(path: Path, state: dict) -> None:
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, path)


def _full_pool(phase: int) -> list:
    if phase >= 2:
        return list(SEED_POOL) + list(EXPANDED_POOL)
    return list(SEED_POOL)


def get_daily_message(db_path: str, today: datetime = None) -> str:
    """Return today's variety message.

    Special days return a fixed override without consuming rotation state.
    Phase 1 cycles through SEED_POOL (8 msgs). After that advances to phase 2
    (seeds + EXPANDED_POOL, 20 msgs) and reshuffles each time the pool empties.
    """
    if today is None:
        today = datetime.now()

    mmdd = today.strftime("%m-%d")
    if mmdd in SPECIAL_DAYS:
        log.info("Special day %s — returning override, rotation unchanged.", mmdd)
        return SPECIAL_DAYS[mmdd]

    path = _state_path(db_path)
    state = _load_state(path)

    if not state["remaining"]:
        cur = state.get("phase", 1)
        used_count = len(state.get("used", []))
        if cur == 1 and used_count == 0:
            # First ever run — fill phase 1
            new_phase = 1
        elif cur == 1:
            # Phase 1 just exhausted — advance to phase 2
            new_phase = 2
            log.info("Phase 1 complete — advancing to phase 2 (seeds + expanded pool).")
        else:
            # Phase 2 exhausted — reshuffle
            new_phase = 2
            log.info("Rotation exhausted — reshuffling phase 2 pool.")
        pool = _full_pool(new_phase)
        random.shuffle(pool)
        state = {"phase": new_phase, "remaining": pool, "used": []}

    msg = state["remaining"].pop(0)
    state["used"].append(msg)
    _save_state(path, state)
    log.info("Variety: phase=%s, %s message(s) left in rotation.", state["phase"], len(state["remaining"]))
    return msg


def preview_rotation(db_path: str, n: int) -> list[str]:
    """Simulate the next n picks without mutating state. Returns list of messages."""
    import copy
    path = _state_path(db_path)
    state = copy.deepcopy(_load_state(path))
    results = []
    # Use a seeded-but-separate RNG so preview is repeatable without affecting
    # the global random state used by actual sends.
    rng = random.Random()
    for _ in range(n):
        if not state["remaining"]:
            cur = state.get("phase", 1)
            used_count = len(state.get("used", []))
            if cur == 1 and used_count == 0:
                new_phase = 1
            elif cur == 1:
                new_phase = 2
            else:
                new_phase = 2
            pool = _full_pool(new_phase)
            rng.shuffle(pool)
            state = {"phase": new_phase, "remaining": pool, "used": []}
        msg = state["remaining"].pop(0)
        state["used"].append(msg)
        results.append(msg)
    return results


def reset_rotation(db_path: str) -> None:
    path = _state_path(db_path)
    if path.exists():
        path.unlink()
        log.info("Rotation state deleted: %s", path)
    else:
        log.info("No rotation state file found at %s", path)


def rotation_status(db_path: str) -> dict:
    path = _state_path(db_path)
    state = _load_state(path)
    return {
        "state_file": str(path),
        "exists": path.exists(),
        "phase": state.get("phase", 1),
        "remaining": len(state.get("remaining", [])),
        "used": len(state.get("used", [])),
        "total_in_phase": len(_full_pool(state.get("phase", 1))),
    }
