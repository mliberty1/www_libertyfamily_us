# Gift exchanges

Who has whom for gifts and stockings, at `/exchange`. This site is the
record: the spreadsheets are no longer needed once their years are
entered.

## What people see

- On the front page and on `/exchange/`, a signed-in person sees a card
  for each of their assignments this year: the exchange, "Pat, you
  have NAME", the dollar limit, the item limit, and any note. Only their own.
- "See everyone's names" leads to a table per exchange, givers down the
  side and years across, like the spreadsheet. A person can open the
  exchanges of a circle they give or receive in, or are signed up for.
  Admins can open all of them.
- Nothing is shown until an admin publishes it.
- "This year" is the calendar year, so the cards change on January 1.

## Terms

- **Circle**: one side of the family. Its exchanges are drawn together.
- **Exchange**: gifts or stockings, with its usual limits.
- **Year**: one year of an exchange, with its own copy of the limits, its
  participants, and its assignments. It is not drawn, drawn (a draft only
  admins see), or published.

Limits are whole dollars and a maximum number of items; either can be
left empty. The usual limits are copied when a year is set up, and can
then be changed for that year alone.

## Running a year (admin)

All of this is under Admin, Gift exchanges.

1. Once only: add the circle and its exchanges with their limits, and
   enter earlier years (below). Give every couple a household on the
   People pages; the draw uses households to keep spouses apart.
2. Press "Set up this year". Each exchange gets a sign-up list named
   like "Circle Gifts 2027" with last time's givers invited.
3. Open "Change who is invited" for each exchange and set who is
   invited. Only invited people can sign up; leave anyone who has already
   said no as "Not invited". You can also answer In or Out for someone.
4. Send "Email: invitation". Each invited person gets their own login
   link and the list of exchanges they are asked about, with the limits.
   At the top of their front page they see "Are you in for 2027?" with an
   In and an Out button per exchange.
5. Watch the year page: it lists who is in, who is out, and who has not
   answered. "Email: reminder" goes only to those who have not answered.
6. Press "Draw names". Only people who are In are drawn; anyone who has
   not answered is left out. The page shows the result, which nobody else
   can see, and says if any couple has both people of another couple.
   Draw again as often as you like.
7. Press Publish for each exchange. People now see their cards, and
   signing up is closed. "Take back" hides an exchange again.
8. Send "Email: results". Each giver gets who they have, with the
   limits, and their login link.

Every email is shown before it is sent, with a preview for one person,
and the text can be edited. `{{ exchanges }}` and `{{ assignments }}` are
filled in per person. People who share an email address each get their
own message with their own link, addressed by name.

Names can also be set by hand in the "Who has whom" table, for a
correction or a swap. A year that is entered already, such as a fixed
rotation, needs no set-up or draw.

## The rules of the draw

Always:

- Only that exchange's participants; each gives once and receives once.
- Never yourself, and never someone in your household.
- Never the person you had last time, in either exchange of the circle.
- Never the same person in two exchanges in the same year.

When possible:

- A pairing from earlier years is less likely the more recent it was:
  1/3 as likely for two draws back, 1/2 for three, 3/5 for four, and so
  on. A repeat in the same exchange counts twice.
- A couple should not, between them, have both people of another couple.
  Each time that happens the result is 50 times less likely.

"Last time" counts years that were drawn, so a gap of several years with
no exchange does not age the history. The draw picks one whole valid
result in proportion to its weight, so it does not depend on the order of
the givers (`family/exchange/draw.py`).

If one exchange is published and the other is drawn afterwards, the
published one is left alone and its pairs are still avoided.

## Entering earlier years

On an exchange's "Enter earlier years" page, paste the table copied from
the spreadsheet: the row with the years, then a row per giver. The page
lists each name it found and the person it matched; choose the right
person where it could not tell, or "keep the name only" for someone who
is not on the site (an inactive person is created for the record). The
years are then published at once. This is also how a fixed rotation's
future years are entered.

Years that already have names are left alone unless "Replace" is ticked.
The family's names never go in this repo; they are pasted on that page.

## Loading a prepared file

"Load from a file" on the admin page takes one JSON file holding
circles, exchanges, limits, and years, and enters them all at once:

```json
{"people": {"12": "Pat Example", "15": "Sam Example"},
 "circles": [{"name": "Maple", "exchanges": [
   {"name": "Gifts", "dollar_limit": 60, "item_limit": 4, "note": null,
    "years": {"2026": {"12": 15, "15": 12}}}]}]}
```

People are given by their id on this site (the number in the address of
their admin page). `people` must name everyone the file uses, and each
name must match the person's full name here, so a file made for other
data is refused. Circles and exchanges are found by name or created.
Years are published at once. An exchange or year that already exists is
left alone unless "Replace" is ticked. Nothing is entered if anything in
the file is wrong. Such a file holds names: keep it out of this repo.
