"""Oh Hell rules, as the scorecard page applies them."""
MIN_PLAYERS, MAX_PLAYERS = 3, 12
ROUNDS = 10


def card_counts(player_count):
    """Cards dealt in each round: 10 down to 1, capped by one deck less the
    card turned for trump."""
    most = 51 // player_count
    return [min(ROUNDS - index, most) for index in range(ROUNDS)]


def score(bid, take):
    if take < bid:
        return 0
    return 10 + bid if take == bid else take


def _count(value, most):
    # bool is an int in Python; a scorecard never sends one.
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= most:
        raise ValueError(f'each bid and take must be a whole number from 0 to {most}')
    return value


def check_rounds(rounds, player_count):
    """Validate a finished game's rounds as [{'bids': [...], 'takes': [...]}].

    Returns (detail, totals): the rounds in stored form and each player's
    final score. Raises ValueError with a reason.
    """
    if not MIN_PLAYERS <= player_count <= MAX_PLAYERS:
        raise ValueError(f'a game has {MIN_PLAYERS} to {MAX_PLAYERS} players')
    if not isinstance(rounds, list) or len(rounds) != ROUNDS:
        raise ValueError(f'a finished game has {ROUNDS} rounds')
    detail, totals = [], [0] * player_count
    for cards, entry in zip(card_counts(player_count), rounds):
        bids, takes = (entry.get(key) if isinstance(entry, dict) else None
                       for key in ('bids', 'takes'))
        for values in (bids, takes):
            if not isinstance(values, list) or len(values) != player_count:
                raise ValueError('every round needs a bid and a take for every player')
        bids = [_count(value, cards) for value in bids]
        takes = [_count(value, cards) for value in takes]
        for index in range(player_count):
            totals[index] += score(bids[index], takes[index])
        detail.append({'cards': cards, 'bids': bids, 'takes': takes})
    return detail, totals


def running_totals(detail):
    """Per round, each player's (bid, take, total so far), for the history page."""
    totals, rows = None, []
    for entry in detail:
        totals = totals or [0] * len(entry['bids'])
        cells = []
        for index, (bid, take) in enumerate(zip(entry['bids'], entry['takes'])):
            totals[index] += score(bid, take)
            cells.append((bid, take, totals[index]))
        rows.append((entry['cards'], cells))
    return rows
