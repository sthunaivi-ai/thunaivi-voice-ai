# Security policy

thunaivi handles phone calls, customer names and numbers, and bookings, so we take security
seriously.

## Reporting a security problem

**Please do not open a public issue for security problems.**

Report it privately: on the repository page open **Security → Report a vulnerability**
(GitHub private vulnerability reporting). Include what is affected, how to reproduce it and what
an attacker could do. We will reply as soon as we can and tell you when it is fixed. We are happy
to credit you, if you want.

Examples of security problems:

- one business seeing another business's calls, bookings or contacts
- logging in without a password, or getting admin rights
- running commands on the server, or reading its files
- making the system call numbers it should not (toll fraud)
- leaking passwords, phone logins or call transcripts

## Supported versions

Only the latest code on the `main` branch gets security fixes. Update with the steps in the
README (**Upgrading an existing install**).

## Keeping your install safe

- Run `bash setup.sh` so every password is random, and never share your `.env` file.
- Keep only the needed ports open (UDP 5060 and 10000-10999 for calls, TCP 80/443 for the
  dashboard with a domain). The database, AI and dashboard listen on 127.0.0.1 only.
- Change the first admin and owner passwords after you log in.
- Keep the server updated (`sudo apt update && sudo apt upgrade`).
