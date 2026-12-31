import random
from collections import Counter

import pytest

from family.exchange.draw import Draw, DrawError, recency_weight

COUPLES = [('a1', 'a2'), ('b1', 'b2'), ('c1', 'c2'), ('d1', 'd2'), ('e1', 'e2'), ('f1', 'f2')]
PEOPLE = [person for couple in COUPLES for person in couple]
HOMES = {person: couple[0][0] for couple in COUPLES for person in couple}


def make(seed=1, history=(), gifts=PEOPLE, stockings=PEOPLE[:10], homes=HOMES):
    return Draw({'gifts': gifts, 'stockings': stockings}, homes, history, random.Random(seed))


def test_recency_weight():
    assert recency_weight(0) == 0
    assert recency_weight(1) == pytest.approx(1 / 3)
    assert recency_weight(2) == pytest.approx(1 / 2)
    assert recency_weight(1) < recency_weight(5) < 1


@pytest.mark.parametrize('seed', range(25))
def test_hard_rules_always_hold(seed):
    # Last year everyone gave to the next couple along, in both exchanges.
    history = [('gifts', PEOPLE[i], PEOPLE[(i + 2) % 12], 0) for i in range(12)]
    history += [('stockings', PEOPLE[i], PEOPLE[(i + 4) % 10], 0) for i in range(10)]
    draw = make(seed, history)
    result = draw.run()
    assert draw.is_valid(result)
    last_year = {(giver, receiver) for _, giver, receiver, _ in history}
    for exchange, people in draw.participants.items():
        pairs = result[exchange]
        assert sorted(pairs) == sorted(people) == sorted(pairs.values())   # give one, get one
        for giver, receiver in pairs.items():
            assert HOMES[giver] != HOMES[receiver]                        # not self or spouse
            assert (giver, receiver) not in last_year                     # not last year's person
    for giver in draw.participants['stockings']:
        assert result['gifts'][giver] != result['stockings'][giver]        # not the same twice


def test_only_participants_take_part():
    result = make(3).run()
    assert 'f1' in result['gifts'] and 'f1' in result['gifts'].values()
    assert 'f1' not in result['stockings'] and 'f1' not in result['stockings'].values()


def test_couples_covered():
    draw = make()
    assignment = {'gifts': {'a1': 'b1', 'a2': 'c1'}, 'stockings': {'a1': 'c2', 'a2': 'b2'}}
    assert draw.couples_covered(assignment) == [('a', 'b'), ('a', 'c')]
    assignment['stockings']['a2'] = 'd1'
    assert draw.couples_covered(assignment) == [('a', 'c')]


def test_couples_rarely_cover_another_couple():
    covered = sum(len(make(seed).couples_covered(make(seed).run())) for seed in range(30))
    # Without the soft rule this averages well over one per draw.
    assert covered <= 6


def test_recent_pairings_are_less_likely():
    people = ['p', 'q', 'r', 's', 't']
    history = [('gifts', 'p', 'q', 1)]                   # two years ago
    counts = Counter()
    for seed in range(300):
        draw = Draw({'gifts': people}, {}, history, random.Random(seed))
        counts[draw.run()['gifts']['p']] += 1
    assert set(counts) == {'q', 'r', 's', 't'}
    assert counts['q'] < min(counts[other] for other in 'rst') * 0.6


def test_result_does_not_favour_giver_order():
    people = ['p', 'q', 'r', 's']
    counts = Counter()
    for seed in range(600):
        result = Draw({'gifts': people}, {}, (), random.Random(seed)).run()['gifts']
        counts[tuple(result[giver] for giver in people)] += 1
    assert len(counts) == 9                               # every derangement of four
    assert min(counts.values()) > 600 / 9 * 0.55


def test_impossible_draws_say_so():
    with pytest.raises(DrawError):
        Draw({'gifts': ['a1', 'a2']}, HOMES).run()        # only a couple
    with pytest.raises(DrawError):
        Draw({'gifts': ['p', 'q'], 'stockings': ['p', 'q']}, {}).run()   # would repeat
    with pytest.raises(DrawError):
        Draw({'gifts': ['p', 'p', 'q']}, {}).run()
    assert Draw({'gifts': []}, {}).run() == {'gifts': {}}
