# Contributing to thunaivi

Thank you for helping! thunaivi is a Tamil-first AI phone receptionist for small businesses, and
every kind of help matters, not only code.

## Ways to help

| You are good at | You can help with |
|---|---|
| **Tamil** | Better spoken-Tamil replies, greetings and booking sentences; report where the AI's Tamil sounds wrong; collect the ways people say times and dates (spellings Whisper writes) |
| **Testing** | Make test calls with the browser **Test call** page and report what went wrong (see below) |
| **A business** | Tell us what your business needs on calls: features, campaign ideas, call flows |
| **Python / web** | Fix bugs, add features, improve the dashboard |
| **Phones / Asterisk** | SIP providers and 4G GSM gateways tested with thunaivi, Asterisk setup |
| **Writing** | Guides, translations of the README, videos |

## Before you start

1. **Look for an existing issue**, or open a new one and say what you plan to do. For big
   changes, wait for a reply first so your work is not wasted.
2. Read the [Code of Conduct](CODE_OF_CONDUCT.md).

## Reporting a problem

Use **Issues → New issue → Bug report** and include:

- what you did, what you expected and what happened
- the business type and the caller's words (type them; no recordings of real customers)
- the output of `bash check.sh` and of `docker compose logs --tail 100 app`

**Never post** real phone numbers, passwords, `.env` contents, call recordings or customers'
transcripts. Replace them with examples such as `+919876543210`.

## Making a change

1. Fork the repository and create a branch: `git checkout -b fix-booking-time`.
2. Set it up as in the README (**Start it**), on Linux or WSL with Docker.
3. Keep changes small and focused. Follow the style of the code around you.
4. Write the reason in comments only where the code alone does not explain it.
5. Test your change with a browser test call, and describe how you tested it in the pull request.
6. Open a pull request and fill in the form.

## Good principles for this project

- **Tamil first:** anything callers hear should sound like natural spoken Tamil.
- **Small models make mistakes:** let code, not the AI, do things that must be right (dates,
  times, confirming bookings, money).
- **Each business's data stays separate:** every query goes through the tenant database
  connection (row-level security).
- **Free and self-hosted:** no feature should require a paid AI API.

## License

By contributing, you agree that your contribution is shared under the project's
[MIT License](LICENSE).
