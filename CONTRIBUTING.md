# Contributing

Thank you for wanting to help. This project is early, run by one person so far, and meant to be held with the people who use it. Everyone here follows the [code of conduct](CODE_OF_CONDUCT.md).

## What helps most

1. **Run the kit at your own table and tell us what happened.** Open an issue that says who was at the table (a household, a group, a team, with no names), what was hard to fill in, and what the gate got wrong. This is the most useful thing anyone can do right now.
2. **Report a wrong result from the gate or the harness.** Include the record, the answer and what you expected. Write your own example text: do not paste real chats, private records or anyone's personal details.
3. **Fix a bug or improve the docs.** Small pull requests are easiest to review.

## Before you open a pull request

- Python 3 and nothing else. Please do not add dependencies.
- Run the tests from the top of the repo:

  ```
  python3 -m unittest discover -s kit -p 'test_*.py'
  (cd kit/gate && python3 -m unittest)
  (cd kit/harness && python3 -m unittest)
  (cd kit/hooks && python3 -m unittest)
  (cd kit/commitments && python3 -m unittest)
  (cd kit/second-order && python3 -m unittest)
  ```

- If you change a decision the repo states in more than one place, run `python3 ktc.py second-order propagation-index.csv --all` and add a row to `propagation-index.csv` for any new place.
- Write the way the rest of the repo is written: plain words, short sentences, and say what a tool does not do.

## What stays out

- Anyone's real chats, corrections or records, unless they are yours and you choose to share them.
- Names, emails, links to private files, or anything else that points to a person.
- Changes to what a table has written. A table's constitution belongs to that table.

## Licence of what you send

By sending a contribution you agree it is shared under the repo's licences: the Mozilla Public License 2.0 for code (`LICENSE`) and CC BY-SA 4.0 for everything else (`LICENSE-docs`).
