"""Choosing which message to send for a given slot."""

from __future__ import annotations

import random

from .config import Slot
from .state import State


def choose(slot: Slot, state: State, rng: random.Random | None = None) -> str:
    """Pick a message for `slot`, advancing whatever rotation it uses.

    Mutates `state` but does not persist it: the caller saves only after a
    successful send, so a message that failed to deliver comes up again rather
    than being silently consumed.
    """
    rng = rng or random.Random()
    messages = slot.messages

    if slot.pick == "random":
        return rng.choice(messages)

    slot_state = state.slot(slot.id)

    if slot.pick == "sequential":
        index = slot_state.get("next_index", 0)
        if not isinstance(index, int) or not 0 <= index < len(messages):
            index = 0
        slot_state["next_index"] = (index + 1) % len(messages)
        return messages[index]

    # random_no_repeat: shuffle a bag, draw until empty, then reshuffle. This
    # gets variety without the "same message three days running" that plain
    # random allows.
    bag = slot_state.get("bag")
    valid = isinstance(bag, list) and all(isinstance(i, int) for i in bag)
    in_range = valid and all(0 <= i < len(messages) for i in bag)
    if not valid or not in_range or not bag:
        bag = list(range(len(messages)))
        rng.shuffle(bag)
        # Avoid repeating the previous message across a reshuffle.
        last = slot_state.get("last_index")
        if len(bag) > 1 and bag[-1] == last:
            bag[0], bag[-1] = bag[-1], bag[0]

    index = bag.pop()
    slot_state["bag"] = bag
    slot_state["last_index"] = index
    return messages[index]
