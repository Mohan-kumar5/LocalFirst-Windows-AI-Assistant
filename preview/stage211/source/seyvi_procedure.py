"""Session-only symbolic procedure learning for the verified own-counter fixture.

This stores no user content, window identities, history of values or approval.
It has no executor, persistence, model dispatch, network or OS interface.
Only the local fixture's verified-action gate records a receipt.
"""
from dataclasses import dataclass
import math
import re

@dataclass(frozen=True)
class ProcedureHint:
    operation: str = "own-counter-increment"
    check: str = "fresh counter value equals prior value plus one"

class CounterProcedureJournal:
    REQUIRED_SUCCESSES = 2
    MAX_RECEIPTS = 128

    def __init__(self):
        self._receipt_ids = set()
        self._last_tick = None
        self._state = "learning"

    @property
    def state(self):
        return self._state

    def _record_verified(self, receipt_id, before, expected, observed, tick):
        # IDs are the one-shot local gate's consumed nonces, never passed to a
        # provider or saved in a procedure hint. Reject invalid and replayed
        # evidence; stop adding instead of evicting an ID that could replay.
        if (self._state != "learning" or
            type(receipt_id) is not str or
            re.fullmatch(r"[0-9a-f]{32}",receipt_id) is None or
            receipt_id in self._receipt_ids or
            len(self._receipt_ids) >= self.MAX_RECEIPTS or
            any(type(n) is not int for n in (before,expected,observed)) or
            not 0 <= before < 9999 or expected != before + 1 or observed != expected or
            type(tick) not in (int,float) or not 0 <= tick <= 1e12 or not math.isfinite(tick) or
            (self._last_tick is not None and tick <= self._last_tick)):
            return False
        self._receipt_ids.add(receipt_id)
        self._last_tick = tick
        if len(self._receipt_ids) >= self.REQUIRED_SUCCESSES:
            self._state = "review"
            # Evidence has served its purpose. Never store identifiers, values,
            # timestamps or targets in the hint or after the offer.
            self._receipt_ids.clear()
            self._last_tick = None
        return True

    def review(self, choice):
        """Called only by the local user's explicit Keep or Skip UI button."""
        if self._state != "review" or type(choice) is not str:
            return False
        if choice == "keep":
            self._state = "saved"
        elif choice == "skip":
            self._state = "declined"
        else:
            return False
        return True

    def hint(self):
        # Read-only planning evidence. Reading does not call the counter,
        # create a plan, grant consent, or expose IDs and values.
        return ProcedureHint() if self._state == "saved" else None
