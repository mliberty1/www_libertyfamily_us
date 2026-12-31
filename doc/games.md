# Games

Scorecards and the family game history at `/games`.

- `/games/` lists the games. Today that is Oh Hell.
- `/games/oh-hell` is the Oh Hell scorecard, moved here from the
  `oh_hell` repo. Its rules and layout are unchanged.
- `/games/history` is the list of finished games, with a page per game.

## Who can do what

- Anyone can open a scorecard and keep score, signed in or not.
- Signed in, the scorecard offers the family's names as you type, takes an
  optional event such as "Christmas 2026", and saves the game when the
  last round is complete.
- Only signed-in people can see the history. The family's names are not
  sent to a signed-out scorecard either.
- The person who scored a game, or an admin, can remove it from the
  history.

## How a game is saved

The scorecard saves about a second after the last entry of the last
round, and again after any later correction, so the history matches the
card. Each game carries an identifier made when it starts; saving the
same game again replaces what was stored. The Summary pop-up says whether
the game was saved and links to it, and opening Summary retries a save
that failed.

The server works out the scores from the bids and tricks; it does not
trust totals from the browser. A game started signed out is not saved:
sign in first, then start the game.

A player whose name was picked from the family list is linked to that
person, which is what "games with Pat" in the history uses. Any other
name is a guest.

## Data

- `game_results`: game, date, optional event, who scored it, and the
  per-round detail as JSON.
- `game_players`: one row per player with seat, name, optional person,
  and final score.

Both are general. Adding a game means a scorecard page that posts its
result, an entry in `GAMES` in `family/games/__init__.py`, and a way to
show its per-round detail on the result page.
