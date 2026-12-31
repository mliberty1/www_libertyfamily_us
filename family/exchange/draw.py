"""Drawing names for one circle's exchanges in one year.

Pure logic with no database access, so it can be tested on its own. People
and exchanges are any hashable keys. See doc/exchange.md for the rules.
"""
import math
import random

COUPLE_PENALTY = 0.02     # weight factor each time a couple covers another couple
STEPS_PER_GIVER = 400     # random-walk length, per assignment being drawn
START_ATTEMPTS = 200


class DrawError(Exception):
    """No assignment satisfies the hard rules."""


def recency_weight(age):
    """How much less likely a pairing from `age` drawn years back is.
    0 for last year (never repeat), then 1/3, 1/2, 3/5, ... rising toward 1."""
    return 1.0 - 1.0 / (1.0 + age / 2.0)


class Draw:
    """participants: {exchange: [person, ...]}; everyone gives once and
    receives once within each exchange they are in.

    household: {person: key}; people with the same key never draw each other.
    history: [(exchange, giver, receiver, age)] with age 0 for the most recent
    earlier year. Exchanges absent from participants still count as history.
    """

    def __init__(self, participants, household=None, history=(), rng=None):
        self.participants = {key: list(people) for key, people in participants.items()}
        self.household = household or {}
        self.rng = rng or random.Random()
        self.pair_weight = {}     # (exchange, giver, receiver) -> weight, 0 = forbidden
        for exchange, people in self.participants.items():
            if len(people) != len(set(people)):
                raise DrawError('someone is listed twice')
            for giver in people:
                for receiver in people:
                    self.pair_weight[exchange, giver, receiver] = (
                        0.0 if self._same_home(giver, receiver) else 1.0)
        for past_exchange, giver, receiver, age in history:
            factor = recency_weight(age)
            for exchange in self.participants:
                key = (exchange, giver, receiver)
                if key in self.pair_weight:
                    # Counted twice for a repeat within the same exchange.
                    self.pair_weight[key] *= factor * (factor if exchange == past_exchange else 1)

    def _same_home(self, a, b):
        if a == b:
            return True
        home = self.household.get(a)
        return home is not None and home == self.household.get(b)

    # --- Scoring a complete assignment: {exchange: {giver: receiver}} ----------

    def couples_covered(self, assignment):
        """[(giving household, receiving household)] where the givers of one
        household have, between them, both (or all) members of another."""
        members, given = {}, {}
        for people in self.participants.values():
            for person in people:
                home = self.household.get(person)
                if home is not None:
                    members.setdefault(home, set()).add(person)
        for pairs in assignment.values():
            for giver, receiver in pairs.items():
                home = self.household.get(giver)
                if home is not None:
                    given.setdefault(home, set()).add(receiver)
        return sorted((home, other) for home, receivers in given.items()
                      for other, people in members.items()
                      if other != home and len(people) > 1 and people <= receivers)

    def is_valid(self, assignment):
        seen = {}
        for exchange, pairs in assignment.items():
            for giver, receiver in pairs.items():
                if self.pair_weight.get((exchange, giver, receiver), 0.0) <= 0.0:
                    return False
                # Never the same person in two exchanges of the same year.
                if seen.setdefault((giver, receiver), exchange) != exchange:
                    return False
        return True

    def log_weight(self, assignment):
        total = math.log(COUPLE_PENALTY) * len(self.couples_covered(assignment))
        for exchange, pairs in assignment.items():
            for giver, receiver in pairs.items():
                total += math.log(self.pair_weight[exchange, giver, receiver])
        return total

    # --- Sampling ---------------------------------------------------------------

    def _start(self):
        """Any valid assignment, found by filling the most constrained giver first."""
        for _ in range(START_ATTEMPTS):
            assignment, taken_pairs, failed = {}, set(), False
            for exchange, people in self.participants.items():
                pairs, free = {}, set(people)
                while len(pairs) < len(people) and not failed:
                    options = {
                        giver: [r for r in free
                                if self.pair_weight[exchange, giver, r] > 0
                                and (giver, r) not in taken_pairs]
                        for giver in people if giver not in pairs}
                    giver = min(options, key=lambda g: (len(options[g]), self.rng.random()))
                    if not options[giver]:
                        failed = True
                        break
                    receiver = self.rng.choice(options[giver])
                    pairs[giver] = receiver
                    free.discard(receiver)
                    taken_pairs.add((giver, receiver))
                assignment[exchange] = pairs
                if failed:
                    break
            if not failed and self.is_valid(assignment):
                return assignment
        raise DrawError('no assignment satisfies the rules; check the participants, their '
                        'households, and last year\'s lists')

    def run(self):
        """A valid assignment drawn in proportion to its weight.

        Starts from any valid assignment and repeatedly proposes swapping two
        givers' recipients, keeping a swap with probability weight ratio
        (Metropolis). The result does not depend on the order of the givers.
        """
        current = self._start()
        current_weight = self.log_weight(current)
        slots = [(exchange, giver) for exchange, people in self.participants.items()
                 for giver in people]
        swappable = [exchange for exchange, people in self.participants.items() if len(people) > 1]
        if not swappable:
            return current
        for _ in range(STEPS_PER_GIVER * len(slots)):
            exchange = self.rng.choice(swappable)
            a, b = self.rng.sample(self.participants[exchange], 2)
            pairs = current[exchange]
            pairs[a], pairs[b] = pairs[b], pairs[a]
            if self.is_valid(current):
                weight = self.log_weight(current)
                if weight >= current_weight or self.rng.random() < math.exp(weight - current_weight):
                    current_weight = weight
                    continue
            pairs[a], pairs[b] = pairs[b], pairs[a]     # undo
        return current
