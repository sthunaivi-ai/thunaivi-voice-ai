<img src="app/voiceagent/dashboard/static/logo.png" alt="thunaivi" height="44">

# thunaivi: Open-Source AI Voice Agent & Phone Receptionist (Self-Hosted)

[![License: MIT](https://img.shields.io/badge/License-MIT-4A3AFF.svg)](LICENSE)
![Language: Tamil first](https://img.shields.io/badge/voice-Tamil%20first-4A3AFF)
![Self-hosted](https://img.shields.io/badge/self--hosted-no%20paid%20AI%20APIs-4A3AFF)
[![Sponsor](https://img.shields.io/badge/%E2%9D%A4-Sponsor-4A3AFF)](#support-thunaivi)

**thunaivi** (துணைவி, "helper") is an AI voice agent that **answers your business phone in
Tamil**, 24 hours a day. It answers questions about your shop or clinic, **books appointments**,
takes messages, transfers callers to staff, and **calls your customers** for reminders and
payment follow-ups. It runs on your own server with free, open-source AI (Whisper, Ollama,
Piper, Pipecat, Asterisk). No monthly AI fees.

### ▶ Watch a real call (1:43, turn the sound on)

[![A real Tamil phone call: thunaivi answers, gives the shop hours, finds free times and books an AC technician for 11 AM after the caller says yes](docs/demo.gif)](https://github.com/sthunaivi-ai/thunaivi-voice-ai/blob/main/docs/demo.mp4)

*Click the picture for the video with sound ([docs/demo.mp4](docs/demo.mp4)). A real call to
thunaivi on our test server, with the real pauses. The test caller's voice is computer-made.*

**Who it is for:** clinics, salons, repair and service businesses, restaurants, shops, schools,
real estate and any small business in Tamil Nadu that misses calls. See all the
[use cases, with videos](#use-cases). Don't want to set it up yourself?
[We can do it for you](#want-it-set-up-for-your-business).

### Why thunaivi

*The free, open-source AI receptionist that answers your business phone in Tamil: no monthly
fees, no GST needed, runs on a free server.*

| | thunaivi | Most other AI phone agents |
|---|---|---|
| **Tamil-first** | Understands how people really say times and dates (பதினொரு மணி, பத்தரை, நாளைக்கு) and replies in spoken Tamil | English-first; Tamil is an add-on |
| **AI cost** | 100% free, open-source AI on your own server | Paid AI services, billed per minute |
| **Ready to use** | Dashboard, bookings, campaigns, payment reminders, call flow builder | Often a toolkit: you build the business features yourself |
| **Phone line** | A SIP provider, or your own mobile SIM in a 4G gateway box (no GST needed) | Usually a paid SIP provider |
| **Server** | Runs on a free server without a GPU (Oracle Cloud Always Free) | Often a GPU or paid cloud |
| **Safe bookings** | Saves a booking only after the caller says yes to the read-back | Trusts the AI to get it right |
| **Many businesses** | One server, many businesses, each with its own data and login | Usually one business per setup |
| **License** | MIT: free for anyone, even commercial use | Varies; some stricter licences |

## Use cases

### Watch each one (real calls, sound on)

Click a picture to play the video. Every video is one real call to thunaivi on our test server,
with the real pauses. The test caller's voice is computer-made; Tamil with English below.

<table>
<tr>
<td width="33%" valign="top"><a href="https://github.com/sthunaivi-ai/thunaivi-voice-ai/blob/main/docs/demo.mp4"><img src="docs/videos/booking.png" alt="Booking video"></a><br><b>Book an appointment</b> · 1:43<br>Gives the hours, offers free times, reads the booking back, books after the caller's yes.</td>
<td width="33%" valign="top"><a href="https://github.com/sthunaivi-ai/thunaivi-voice-ai/blob/main/docs/videos/questions.mp4"><img src="docs/videos/questions.png" alt="Questions video"></a><br><b>Answer questions</b> · 0:54<br>Address, lunch price, home delivery: only from the facts the owner wrote.</td>
<td width="33%" valign="top"><a href="https://github.com/sthunaivi-ai/thunaivi-voice-ai/blob/main/docs/videos/keypad.mp4"><img src="docs/videos/keypad.png" alt="Keypad menu video"></a><br><b>Keypad menu</b> · 0:40<br>"Press 1 to book": the caller presses 1 and the AI checks a free time.</td>
</tr>
<tr>
<td valign="top"><a href="https://github.com/sthunaivi-ai/thunaivi-voice-ai/blob/main/docs/videos/message.mp4"><img src="docs/videos/message.png" alt="Message video"></a><br><b>Take a message</b> · 1:06<br>A party order for 25 people: asks the name and saves a message for the owner.</td>
<td valign="top"><a href="https://github.com/sthunaivi-ai/thunaivi-voice-ai/blob/main/docs/videos/transfer.mp4"><img src="docs/videos/transfer.png" alt="Transfer video"></a><br><b>Pass a complaint to the owner</b> · 0:34<br>Hears a complaint and transfers the call to the owner's phone.</td>
<td valign="top"><a href="https://github.com/sthunaivi-ai/thunaivi-voice-ai/blob/main/docs/videos/reminder.mp4"><img src="docs/videos/reminder.png" alt="Appointment confirmation call video"></a><br><b>AI calls: confirm an appointment</b> · 0:30<br>The AI calls the customer; they press 1 and "Confirm" is saved.</td>
</tr>
<tr>
<td valign="top"><a href="https://github.com/sthunaivi-ai/thunaivi-voice-ai/blob/main/docs/videos/feedback.mp4"><img src="docs/videos/feedback.png" alt="Rating call video"></a><br><b>AI calls: ask for a rating</b> · 0:28<br>The customer presses 5; the rating is saved in the campaign.</td>
<td valign="top" colspan="2"><b>Not in a video yet</b><br>Cancelling a booking by voice and payment-reminder calls are built and tested, but our demo
calls were not clean yet: the AI sometimes misses a "cancel" request, and on a CPU-only server the first
reply in a payment call is slow (about 30 seconds). Videos will follow when these are fixed.</td>
</tr>
</table>

### By type of business

| Business | When customers call | When the AI calls them |
|---|---|---|
| Clinics, dentists, hospitals | Book appointments; timings, doctor days, fees | Appointment reminders the day before; follow-up visits; a rating after the visit |
| Salons, spas, beauty parlours | Book a slot; service prices | Appointment confirmation; a rating |
| AC and appliance repair, plumbers, electricians, pest control | Book a technician visit; visit charges; complaints go to the owner | Visit confirmation; yearly service due; maintenance (AMC) fee reminders |
| Restaurants, caterers, sweet shops | Address, menu, prices, delivery; table booking; party orders as a message | Confirm cash-on-delivery orders; a rating |
| Shops and online sellers | Timings; stock questions as a message to the owner | Confirm cash-on-delivery orders before sending |
| Schools, colleges, tuition and coaching centres | Admission and fee questions; a message for the office | Fee reminders; parent meeting reminders |
| Finance companies, chit funds, lenders | Keypad helpline: how to pay, or the accounts team | EMI and due reminders, with the promised pay date saved (only 8 AM to 7 PM) |
| Real estate | Book a site visit; project questions | Follow-up calls after an enquiry |
| Gyms, yoga, sports academies | Book a trial class; timings and fees | Renewal and fee reminders |
| Vehicle service centres | Book a service slot | Service due reminders |
| Diagnostic labs | Book a home sample collection; test prices | A reminder before the visit |
| Landlords, PGs, hostels | Questions; a message for the owner | Rent reminders |

Every business gets its own number, greeting, facts, bookings and dashboard login on the same server.

Another test call, audio only: [samples/ai_voice_test_call.wav](samples/ai_voice_test_call.wav)

A customer calls a business phone number, and an AI answers in Tamil: it answers questions,
books appointments or tables, takes messages, transfers to a human, and hangs up politely.
The AI can also call customers (reminders, confirmations, follow-ups). One server serves many
businesses, each with its own number, greeting, instructions and data.

```
Phone call ──► Asterisk ──► AI app ──────────────────────────► Asterisk ──► caller hears reply
 (softphone    (phone       listen (Whisper, Tamil)
  or SIP        system)     think  (Ollama LLM + tools) ──► PostgreSQL ◄── Dashboard (owners, admin)
  trunk)                    speak  (Piper Tamil voice)
```

Everything is open source and runs on your own server. No paid AI APIs.

## Status: Week 5 (payment reminders and the call flow builder added)

| Works |
|---|
| Inbound calls, routed by number to the right business |
| **Real phone numbers**: SIP trunk settings ready, switch on with `trunk.sh` |
| Tamil conversation, take a message, polite hang-up |
| **Bookings** for anything (technician visits, tables...) with opening hours and capacity |
| **Keypad menu (IVR)**: "press 1 for booking, 2 for the owner", or just speak |
| **Transfer to a human**, to a staff softphone or a mobile number; if nobody answers, the AI takes a message |
| **Call customers yourself**: a **Call** button in the dashboard rings your phone, then the customer, showing the business number. Saved under Calls |
| **Outbound calls and campaigns**: the AI calls a list of people, retries, saves each answer |
| **Payment reminders** (EMI, loans, fees, rent, bills): calls before and after the due date until the person pays or promises a date |
| **Call flow builder**: drag and drop blocks (say, keypad menu, open hours, ask a question, AI, transfer, hang up) to design what callers hear, for any business. Save many flows: one for incoming calls, others for campaigns ("Press 1 to confirm your appointment") |
| **Web dashboard**: each owner sees their calls, messages, bookings and campaigns, and edits their AI. The admin adds businesses. |
| Every call saved: transcript, outcome, message, booking |
| Multi-tenant database: each business only sees its own data |

![Dashboard home page](samples/dashboard-home.png)

Demo businesses:

| Dial | Business | Try |
|---|---|---|
| **100** | Sri Murugan Services (AC/appliance repair) | Keypad menu: press **1** to book a technician, **2** to reach the owner (phone 1002). Or just speak. |
| **200** | Thendral Restaurant | No menu. Ask to book a table for lunch or dinner, or ask for the owner. |

Listen to the AI's voice from a test call: [samples/ai_voice_test_call.wav](samples/ai_voice_test_call.wav)

## What you need

- A **Linux server with a public IP** (a normal VPS; InstaBox will not work for phone calls).
  4 CPU cores / 24 GB RAM is enough for a pilot with a few calls at a time.
- **Docker** with the compose plugin.
- Firewall open for **UDP 5060** (SIP) and **UDP 10000-10999** (call audio), and **TCP 80 + 443**
  if the dashboard has a domain name. Keep every other port closed. The app, dashboard, database
  and AI listen on 127.0.0.1 only (ports 7860, 8080, 8088, 55000, 55432, 55434).

### A free server: Oracle Cloud "Always Free"

Good for testing real phone calls at no cost (app-to-app calls with Linphone or Zoiper; a
normal +91 number still needs a paid SIP provider).

1. Sign up at cloud.oracle.com. Pick **India West (Mumbai)** or **India South (Hyderabad)** as
   the home region (it cannot be changed later). A card is asked for verification only.
2. Compute → Instances → Create: image **Ubuntu 24.04**, shape **Ampere A1** (ARM),
   4 OCPU and 24 GB RAM (shown as "Always Free"). Download the SSH private key it makes.
   "Out of capacity" means try again later or another availability domain.
3. Networking → your subnet → Security List → Add Ingress Rules (source `0.0.0.0/0`):
   UDP **5060**, UDP **10000-10999** (and TCP 80, 443 only if you add a domain).
4. Copy this folder to the server and run the installer (it installs Docker, opens the same
   ports in the server's own firewall, which Oracle blocks by default, and starts everything):

```bash
scp -i oracle.key -r voice ubuntu@<public-ip>:~
ssh -i oracle.key ubuntu@<public-ip>
cd voice && sudo bash install.sh
```

## Start it (about 15 minutes, mostly downloads)

**Want an AI assistant to install it for you?** Copy the ready-made prompt from
[docs/install-with-ai.md](docs/install-with-ai.md) into Claude Code, Google Antigravity, Cursor,
Copilot or a similar tool. It installs thunaivi on your own computer for a browser test call.

`install.sh` above does all of this on a fresh Ubuntu server. By hand:

```bash
cd voice
bash setup.sh                 # creates passwords and prints the softphone logins. Save them!
                              # behind NAT? run: bash setup.sh <your-public-ip>
docker compose up -d --build
docker compose exec ollama ollama pull qwen3:4b-instruct
docker compose logs -f app    # wait for "Ready for calls"

# Your admin login for the dashboard (prints the password once):
docker compose exec app python -m voiceagent.cli admin create you@example.com

# Make your public number reach a business (here: the demo business on 100):
docker compose exec app python -m voiceagent.cli number add +919876543210 --business 100

# Check everything works (says what to fix, in plain words):
bash check.sh
```

## Open the dashboard

**With a domain name (for business owners):** point a domain such as `app.yourcompany.in` to the
server's IP (a DNS "A" record), put it in `.env` as `DASHBOARD_DOMAIN=app.yourcompany.in`, open
TCP ports 80 and 443, then:

```bash
docker compose --profile web up -d    # starts Caddy, which gets a free HTTPS certificate
```

Open `https://app.yourcompany.in` and log in with your admin login.

**Without a domain (just you, for testing):** from your own computer run
`ssh -L 8080:127.0.0.1:8080 <user>@<server-ip>` and open `http://localhost:8080`.

In the dashboard:

| Who | Can do |
|---|---|
| **Admin** (you) | Add businesses, their phone numbers and owner logins (the password is shown once; send it to the owner). Set each business's call limit. Reset passwords. Open any business to see what its owner sees. |
| **Business owner** | See calls with the full conversation, messages, bookings (and cancel them). Edit the greeting, business details, staff number and keypad menu. Set up what can be booked and the open hours. Create campaigns from a CSV file, start and pause them, see each person's answer. Make a test call to their own phone. |

## Make a test call

**Easiest: in the browser.** Open the dashboard, log in to a business, and click **Test call**
in the menu. Press **Start call**, allow the microphone, and talk. The dashboard connects you to
the AI exactly like a phone line does (same AI, settings, bookings and call flows), and shows how
many seconds the AI takes to answer. Use headphones. It needs HTTPS (or `localhost`), because
browsers only allow the microphone on secure pages. Transfers to staff cannot ring from the
browser: the page shows the number the AI would ring. This works even before you have UDP ports
or a phone number from a phone company (the business only needs a number in the dashboard,
like the demo's 100).

**With a softphone (tests the real phone path):**

1. Install a free softphone app on your mobile or PC: **Linphone** or **Zoiper**.
2. Add a SIP account with the **1001** login printed by `setup.sh`:
   domain `<server public IP>`, transport **UDP**. This is you, the customer.
3. To test transfers, log in as **1002** (the staff/owner phone) on a second device or app.
4. Dial **100** or **200** from 1001 and talk in Tamil.

See saved calls and bookings:

```bash
docker compose exec db psql -U postgres voiceagent -c \
  "SELECT started_at, number, caller, outcome, message FROM calls ORDER BY started_at DESC LIMIT 10;"
docker compose exec db psql -U postgres voiceagent -c \
  "SELECT starts_at, customer_name, customer_phone, notes, status FROM bookings ORDER BY starts_at;"
```

## Connect your real phone number

A SIM card number (like a Jio/Airtel mobile) **cannot connect to the server directly**. You need a
**SIP trunk**: a phone line from a phone company that delivers calls over the internet. Two ways:

1. **Keep your mobile number (simplest):** get a SIP trunk with a virtual number from an Indian
   provider (for example Tata Tele Business, Airtel Business, Jio Business, Exotel; business KYC
   needed). Then forward your mobile to that number: dial `**21*<virtual number>#` on the phone
   (`##21#` to stop). Customers still dial your mobile number, and the AI answers.
   Forwarded calls may cost you per minute on your mobile plan.
2. **New business number:** take a number from the same kind of provider and publish that.

Do **not** use a "GSM gateway" (a box with SIM cards) for this. Connecting SIM calls to internet
calling needs a licence in India.

Ask the provider for: **SIP server address, port, username, password**, and which **number format**
they want (+91..., 91..., 0... or 10 digits). Then:

```bash
nano .env           # fill in TRUNK_HOST, TRUNK_USERNAME, TRUNK_PASSWORD, TRUNK_DIAL_FORMAT, OUTBOUND_CALLER_ID
bash trunk.sh       # writes the settings and reloads Asterisk
bash trunk.sh --status   # "Registered" = connected
docker compose restart app   # the app reads the new .env settings
```

Calls from the provider for a number the system doesn't know go to `TRUNK_DEFAULT_NUMBER`
(your number, already set in `.env.example`). So the provider's own number format doesn't matter.

### Staff calling customers themselves

Once the trunk works, staff can call any customer from their softphone app (for example the
**1002** login): dial **0** and the 10-digit number, like `0 98765 43210` (a landline:
`0 44 2345 6789`). The customer sees the business number (`OUTBOUND_CALLER_ID`), not the staff
member's own number. Nothing more to set up: `trunk.sh` switches it on.

- Indian numbers only, at most 4 such calls at the same time, and 1 hour per call. This stops a
  stolen softphone password from running up a big bill.
- Without a trunk, dialing 0 + a number gives a busy tone.
- They are saved under **Calls** as "Your call" (with the result) when the softphone belongs to
  one business: it is a login's **My phone** (Account page) or that business's staff number. A
  softphone shared by two businesses still calls out, but the call is not saved.
- Short numbers work as before: 100 / 200 reach the AI, 1001-1099 ring each other.

### The Call button in the dashboard (click to call)

Staff can also call a customer from the dashboard, without typing the number on a phone:

- **Calls** page: the dialpad on the right (on a phone, at the top). Tap or type the number,
  then **Call**. Hold ⌫ to clear.
- A call's page: **Call back**.
- A campaign: **Call myself** on a person's row (not shown for people marked "Do not call").

What happens:

1. Your phone rings first: your own phone from **Account → My phone** (each login can set
   one), otherwise the **staff number** in **AI receptionist** settings. A softphone (1002) or a
   mobile number.
2. When you pick up, the customer's phone rings. They see the business number
   (`OUTBOUND_CALLER_ID`).
3. The call is saved under **Calls** as "Your call", with the result: Talked, No answer, Busy,
   Could not connect, or "You did not pick up". Calls you make are not recorded.

It needs the trunk for real customers (and for a staff mobile number). Without a trunk you can
try it softphone to softphone: set the staff number to 1002, log in to 1001 and 1002, and call
**1001** from the dashboard. The same limits apply: Indian numbers only, at most 4 outside calls
at once.

Numbers on the **do-not-call list** cannot be called with the Call button.

## Daily work in the dashboard

- **Messages to call back.** Calls → **To call back** lists messages nobody has dealt with
  (the count is on the Overview page too). Press **Done** after you call them back; **Undo** puts
  it back.
- **Search.** The search box on Calls finds a number (any form: `98765 43210`, `098765...`,
  `+91...`), a caller's name, words in a message, or your notes.
- **A customer's history.** A call's page lists earlier calls with the same number.
- **Notes.** Write notes on any call (only your team sees them). They are searchable.
- **Live calls.** While a call is going on, its page updates by itself every 5 seconds.
- **Calls stuck "In progress".** If the app or Asterisk restarts during a call, the call's end is
  never reported. The app closes such calls after the call time limit (`MAX_CALL_SECONDS`) plus
  5 minutes (calls you made: after 65 minutes). They show "Ended (no result)".
- **Bookings.** **Add booking** for walk-ins and people who called your mobile; **Move** a
  booking to another free time (if the new time is not free, nothing changes);
  **Remind tomorrow's customers** makes a paused campaign that calls everyone booked for
  tomorrow (check it, then press Start).
- **Closed days.** Booking hours → **Closed days**: add holidays and leave. On those days the AI
  tells callers you are closed and takes messages, takes no bookings, and campaigns do not call.
  A call flow's "open hours" step takes the closed way.
- **Do-not-call list.** Campaigns → **Do-not-call list**. People who tell the AI "don't call me
  again" are added by themselves; you can add or remove numbers, or press **Do not call** on a
  call's page. Campaigns skip these numbers, even campaigns made earlier.
- **Download CSV.** Calls (follows the tab and search you are on), Bookings, and each campaign.
  Opens in Excel with Tamil names intact.
- **Alerts.** AI receptionist → **Alerts**: an email and/or a webhook for every new message and
  booking, sent the moment the AI saves it. **Send a test alert** checks them. Email needs a mail
  server in `.env` (`SMTP_*`, see Settings below). The webhook gets JSON
  (`{"event": "message", "business", "title", "details", "link"}`) at an `https://` address, for
  connecting other tools (WhatsApp senders, Slack, a CRM). For safety, webhooks only go to public
  internet addresses, never to this server's own services.

## Outbound calls and campaigns

The AI can call people: appointment reminders, booking confirmations, payment follow-ups, feedback.
You can test now, without a SIP trunk, by letting it call your **1001** softphone:

```bash
docker compose exec app python -m voiceagent.cli call 1001 --business 100
```

A campaign is a list of people with one goal. Make a CSV file with columns `phone,name,details`:

```
phone,name,details
9876543210,Raja,AC serviced on 10 June
9123456780,Priya,AC serviced on 2 July
```

```bash
docker compose exec -T app python -m voiceagent.cli campaign create --business 100 \
  --name "AC service reminder" \
  --goal "Remind them their AC service is due and book a technician visit" \
  --opening "வணக்கம் {name}! ஸ்ரீ முருகன் சர்வீசஸ்-லிருந்து பேசுகிறோம்." \
  --csv - < people.csv
docker compose exec app python -m voiceagent.cli campaign start <campaign-id> --business 100
docker compose exec app python -m voiceagent.cli campaign status <campaign-id> --business 100
```

- It calls only between `--hours` (default 10:00-19:00), at most `--parallel` calls at once
  (default 1) and within the business's call limit.
- No answer: it tries again after `--retry` minutes (default 120), up to `--attempts` times (default 2).
- The AI saves each person's answer (for example "confirmed for Monday"). If someone says
  "don't call me", they are marked `do_not_call`.
- Indian rules: use campaigns for your **own customers** (reminders, confirmations, service calls).
  Promotional calls need TRAI DLT registration and a 140-series number, and must skip DND numbers.

## Payment reminders

For anyone who collects money: loans and EMIs, school fees, rent, chit funds, bills. In the
dashboard: **Campaigns → Payment reminders**.

1. Upload a CSV with `phone,name,amount,due_date,details`
   (for example `9876543210,Raja,4500,10-12-2026,Loan 4521 EMI 12 of 24`).
2. Write how people can pay (UPI ID, office address...). The AI tells them this.
3. Pick the days to call: for example 3 days before, on the due date, and 3 days after.
4. Press **Start calling**.

On each call the AI first checks it is talking to the right person, and only then says the amount.
It is polite and never threatens. It saves one answer: **paid**, **promised** (with the date),
**cannot pay**, **disputes the amount**, or **not available**. Calls stop once someone has paid,
promised a date or disputed; "not available" and no answer move on to the next reminder day.
The campaign page shows the total due, paid and promised, and flags **promises that were missed**.
You can mark someone **Paid** yourself, or **Call again**.

Payment reminders only call between **08:00 and 19:00** (RBI fair-practice rule for collections);
the database refuses other hours.

## Call flow builder

Dashboard → **Call flows**. A business can save many flows (up to 50). Start from a ready-made
one or a blank one; **Copy** makes a new version without touching the old one.

- **Incoming calls**: open a flow and switch on **Use for incoming calls** (one flow at a time).
- **Campaigns**: in **New campaign**, choose **Follow a call flow** instead of **The AI talks**, and
  pick the flow. The key each person presses is saved as their answer (for example
  "Appointment: Confirm"). Payment reminders always use the AI, never a flow.
- A flow used by a campaign cannot be deleted (copy it to make changes for new campaigns).

Ready-made flows:

| For campaigns (we call the customer) | For incoming calls |
|---|---|
| Confirm appointments: 1 confirm, 2 change the time (the AI finds a new one), 3 cancel | AI receptionist with open hours |
| Confirm cash-on-delivery orders: 1 confirm, 2 cancel, 3 questions for the AI | **Staff first, AI backup**: in open hours your staff phone rings first, and if nobody picks up the AI takes a message; when closed the AI answers |
| Ask for a rating: 1 to 5; for a low rating the AI asks what went wrong | Keypad menu: bookings, staff, questions; payments helpline; collect details first |

**AI first or staff first?** For most businesses let the AI answer first (no missed calls, at
night, on Sundays, many calls at once) and let callers ask for a person. If you have a front desk
and want a person to answer in the day, use **Staff first, AI backup**: set your open hours and
staff number in it, then switch on **Use for incoming calls**.

**Customer details in sentences**: write `{name}`, `{details}`, `{amount}`, `{due_date}` or
`{business}` in any sentence or AI goal, or click the buttons under the text box. On each campaign
call they become that person's details from the contact list (for example
"வணக்கம் {name}!" → "வணக்கம் Raja!"). A detail that is missing is simply left out.

The editor is made for people who have never used such a tool: click the **+** on a
step and pick what happens next. No dragging is needed (but you can drag steps and arrows too).

| Step | What it does |
|---|---|
| Say | Speaks a sentence |
| Keypad menu | "Press 1 for..., 2 for..."; callers can also say the number or the option name. **Write the menu sentence for me** fills in the Tamil sentence from the options. The choice is saved under the name you give in **Save the choice as**. |
| Open or closed? | Goes one way when open, another when closed (tick the days, pick the times, add a lunch break) |
| Ask a question | Asks and saves the answer (shown on the call page); callers can also type digits and press # |
| AI assistant | The AI takes over with a goal you write, and knows the answers given so far |
| Connect to staff | Rings your staff; if nobody answers, the AI takes a message |
| End the call | Says goodbye and ends the call |

- If nothing comes after a step, the AI takes over the call. Each step shows this ("→ AI takes over").
- A step that is missing something (empty text, no staff number, wrong times) turns orange and says
  what to fix. **Save** stays blocked and jumps to that step until it is fixed.
- **Try it** walks through the flow like a caller, with buttons for the keys, without any phone call.
  Customer details show example values (`{name}` = Raja).
- **Undo** / **Redo** (Ctrl+Z / Ctrl+Y), **Tidy up** puts the steps in neat rows, **Fit** shows the whole flow.
- **Templates** replaces the board with a ready-made flow (nothing is saved until you press Save).

Menus, questions and messages do not use the AI at all, so they are fast and cheap.

## Upgrading an existing install

New installs get everything automatically. If your database was created before Week 5, run these
once, in this order (all are safe to run again):

```bash
docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/001-payments-and-flows.sql
docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/002-flow-library.sql
docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/003-manual-calls.sql
docker compose exec -T db psql -U postgres -d voiceagent < db/upgrade/004-staff-tools.sql
docker compose up -d --build app dashboard
docker compose exec asterisk asterisk -rx "dialplan reload"
```

If you already ran some of them, run only the newer ones and the last two lines. 003 adds the
dashboard's **Call** button calls. 004 adds the staff tools (see "Daily work in the dashboard"):
do-not-call list, closed days, notes, "Done" on messages, each login's own phone, alerts.
`bash check.sh` tells you which upgrade is missing.

002 moves a flow you already drew into **Call flows** under the name "Incoming calls", still
switched on.

## Add or change a business

Use the dashboard: the admin adds the business, its number and the owner's login; the owner fills
in **AI settings** and **Booking setup**. (Everything is stored in PostgreSQL; the demo data in
[db/init/03-demo-data.sql](db/init/03-demo-data.sql) shows the tables.)

Per business you can set:

| Field | What it does |
|---|---|
| `agents.greeting` | First sentence the AI says |
| `agents.instructions` | Business facts (timings, prices, address) and how to behave |
| `agents.ivr` | Optional keypad menu: the spoken menu and what each key does (`say`, `transfer`, `note`) |
| `agents.transfer_number` | Staff number for "talk to a person". Empty = no transfers, the AI takes a message |
| `resources` | What can be booked: name, slot length, how many per slot, opening hours per weekday |

Leave `resources` empty for businesses that don't take bookings; the AI then won't offer it.
Business numbers must not be 1000-1099; those are staff phones.

## Settings (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `OLLAMA_MODEL` | `qwen3:4b-instruct` | The AI brain. Bigger = smarter but slower on CPU. On a 4-CPU server this one wrote much better Tamil than `qwen2.5:3b`; `gemma3:4b` cannot use tools in Ollama, so calls fail. |
| `LLM_TEMPERATURE`, `LLM_TOP_P`, `LLM_PRESENCE_PENALTY` | `0.7`, `0.8`, `1.5` | How the AI writes (Qwen's advice). The penalty stops it repeating one sentence again and again. |
| `LLM_MAX_TOKENS` | `150` | Longest answer, about two or three spoken Tamil sentences. |
| `WHISPER_MODEL` | `small` | Speech recognition. `medium` understands Tamil better but is slower. |
| `TURN_END_SILENCE` | `0.8` | Seconds of caller silence before the AI answers. Lower = faster, but it may cut in when callers pause. |
| `MAX_CALL_SECONDS` | `600` | Calls are ended after this. |
| `TRUNK_HOST`, `TRUNK_USERNAME`, `TRUNK_PASSWORD` | empty | Phone company login. Empty = no trunk. Run `bash trunk.sh` after changing. |
| `TRUNK_REGISTER` | `yes` | `no` if the provider allows your server's IP instead of a login |
| `TRUNK_DEFAULT_NUMBER` | (empty) | Your business number, e.g. `+919876543210`. Trunk calls for unknown numbers go to this number's business |
| `TRUNK_DIAL_FORMAT` | `0` | How the provider wants numbers: `e164`, `91`, `0` or `10` |
| `OUTBOUND_CALLER_ID` | `TRUNK_DEFAULT_NUMBER` | Number shown when the AI calls. Must be one the provider gave you. |
| `RING_SECONDS` | `30` | How long an outbound call rings |
| `DASHBOARD_DOMAIN` | empty | Domain for the dashboard with HTTPS (Caddy). Empty = use an SSH tunnel. Also used for links in alerts. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | empty, `587` | Mail server for email alerts (Gmail: `smtp.gmail.com` with an app password; Zoho; your host). Empty host = no email alerts. |
| `SMTP_FROM` | `SMTP_USER` | Sender address of alerts |
| `SMTP_SECURITY` | `starttls` | `starttls` (port 587) or `ssl` (port 465) |

Each business's maximum simultaneous calls (inbound + outbound) is `businesses.max_concurrent_calls`.

## Project layout

| Folder | What |
|---|---|
| [app/](app/) | The AI call app (Python, FastAPI, Pipecat) and the dashboard ([app/voiceagent/dashboard/](app/voiceagent/dashboard/)) |
| [asterisk/](asterisk/) | Phone system configuration |
| [tts/](tts/) | Tamil voice server (Piper, `ta_IN-google-medium`) |
| [db/init/](db/init/) | Database tables, security rules, demo businesses |
| [db/upgrade/](db/upgrade/) | Changes for databases created by an older version |
| [bench/](bench/) | Speed test for choosing models on your server |
| `setup.sh`, `trunk.sh`, `check.sh` | First-time setup; phone company settings; health check |
| `Caddyfile` | HTTPS for the dashboard |

## Security notes

- SIP servers on the internet get password-guessing attacks within hours. `setup.sh` creates a
  long random password. While testing, it is safer to allow UDP 5060 only from your own IP in the firewall.
- `.env`, `asterisk/pjsip_local.conf`, `asterisk/pjsip_trunk.conf` and `asterisk/ari_local.conf`
  contain passwords. Never commit or share them.
- Only the phone company's server (`TRUNK_HOST`, `TRUNK_IPS`) can send calls in on the trunk.
- Business data is isolated by PostgreSQL Row-Level Security. The app's database user cannot
  read another business's rows even if the code has a bug.
- Dashboard: passwords are stored as scrypt hashes that the app's database user cannot read;
  login is limited to 5 wrong tries per 15 minutes; forms have CSRF protection; the session cookie
  is HttpOnly. Use it over HTTPS (Caddy) or an SSH tunnel, never plain HTTP on the internet.

## Licences

- Tamil voice `ta_IN-google-medium`: trained on OpenSLR 65, **CC-BY-SA 4.0**. Commercial use is
  allowed with attribution.
- Piper is GPL-3.0. It runs as a separate server, so the call app is not linked to it.
- Pipecat (BSD-2), pipecat-asterisk (BSD-2), Asterisk (GPL-2), Ollama (MIT), PostgreSQL.
  Check each model's own licence (for example Qwen) before commercial use.

## Troubleshooting

First run `bash check.sh`. It checks the services, database upgrades, AI model, Tamil voice,
dashboard, Asterisk (CURL, the AI's websocket channel, ARI login, softphones, trunk) and says how
to fix each problem.

- **Transfers don't ring 1002:** transfers use Asterisk's `CURL()` function. Check it is loaded:
  `docker compose exec asterisk asterisk -rx "core show function CURL"`.
- **No audio or one-way audio:** usually NAT. Re-run setup with your public IP
  (`rm asterisk/pjsip_local.conf && bash setup.sh <public-ip>`) and check the firewall ports above.
- **Trunk not "Registered":** check the login in `.env`, run `bash trunk.sh` again, and see
  `docker compose logs asterisk`. Some providers must first allow your server's IP.
- **Staff get a busy tone when dialing 0 + a number:** no trunk yet, 4 staff calls are already
  going on, or the number is not 10 digits after the 0. Run `bash trunk.sh` after changing `.env`.
  If the provider refuses the call, check `TRUNK_DIAL_FORMAT` and that `OUTBOUND_CALLER_ID` is a
  number the provider gave you.
- **The Call button says "Could not connect":** see the next point (it uses the same Asterisk
  connection). "You did not pick up" means your staff phone was not answered in 30 seconds, is
  not logged in, or (a mobile) there is no trunk yet.
- **Outbound calls don't start:** `docker compose logs app | grep -i -E "dialer|asterisk"`.
  "Cannot reach Asterisk ARI" means Asterisk isn't running or `ARI_PASSWORD` doesn't match
  (re-run `bash setup.sh`, then `docker compose restart`).
- **A port is already in use:** something else on the server uses 7860, 8080, 8088, 55000, 55432 or 55434.
- **Dashboard has no HTTPS:** check the domain points to the server (`ping app.yourcompany.in`),
  TCP 80/443 are open, and see `docker compose logs caddy`.
- **Forgot the admin password:** `docker compose exec app python -m voiceagent.cli user reset you@example.com`.

## Tested so far

On a laptop (WSL Linux), **not yet on the server**. The real call app ran against a simulated
Asterisk, the real Tamil voice server and real PostgreSQL. The AI model and speech recognition
were stand-ins.

- Week 1: greeting, take a message, goodbye fully played before hang-up, call saved.
- Week 2: booking a restaurant table by voice (availability check, then booking saved at the right
  time); keypad menu with a wrong key, then key 2 to transfer; the AI transferring when asked for
  the owner; coming back to the AI after a failed transfer.
- Booking engine: 151 checks passed: Tamil and English dates and times (Tamil number words in
  the spellings Whisper writes), spoken Tamil dates and times read back the same, the yes check,
  made-up names, opening hours, capacity, cancellation, and 12 callers at once competing for
  8 tables (exactly 8 booked).
- Week 3: phone number formats (+91, 91, 0, 10 digits); `setup.sh` and `trunk.sh` output;
  trunk calls with odd numbers reaching the right business; linking a number with the CLI; a
  campaign of 3 people (one answered and the AI saved the answer, one never answered, one
  failed), retries, the business call limit, campaign marked finished; a forged request for
  another business's contact refused.
- Week 4 dashboard: 52 checks: login, wrong passwords and lock-out, each owner seeing only their
  own calls, bookings and campaigns (also when guessing another business's ids), CSRF protection,
  saving AI settings, keypad menu and booking hours, campaign upload with bad lines reported,
  test call, the admin adding a business with number and owner login, opening a business,
  password reset and change, logout, HTML escaping, and password hashes hidden from the app.
  Pages checked in a browser screenshot.
- Week 5: 92 checks on amounts, due dates, the reminder schedule, flow checking, menu speech
  ("ரெண்டு", "booking வேணும்"), all 8 ready-made flows, and filling in `{name}`-style details;
  72 dashboard checks (payment campaign form and the 08:00-19:00 rule, Paid / Call again, missed
  promises, the Call flows list, making, saving, copying and deleting flows, the incoming-calls
  switch, campaigns that follow a flow, unfinished or another business's flows refused, other
  businesses blocked, flow text never run as HTML); 26 call checks: payment calls where the person
  promised (date saved) or was not available (moved to the next reminder day), incoming calls
  through a flow (pressing 1, also while the menu is still speaking, saying "ரெண்டு", answering a
  question, hand-over to the AI with the answers, no key at all, flow switched off), and an
  appointment campaign through a flow: each person heard their own name and appointment, and
  pressing 1 or 3 saved "Appointment: Confirm" / "Appointment: Cancel" without using the AI.
  51 checks in a real browser clicking through the call flow page like a user: adding steps with
  +, the "what happens next" list, undo/redo, Try it, menu options, opening hours, Save blocked
  until steps are complete, Tidy up, keyboard, the `{name}` buttons and the saved choice.
  The upgrade scripts were tested on an older database (run twice). Also checked on a phone-size screen.
- Staff calling out: the real Asterisk dialplan (Asterisk 22) with a fake phone company: busy tone
  without a trunk; with one, `0 98765 43210` went out as `09876543210` showing the business number;
  the 5th call at the same time was stopped; 100, 1002 and international numbers unchanged;
  `trunk.sh` output for every number format and with no caller ID.
- Staff tools: 132 checks with a fake mail server, a fake webhook and a fake Asterisk: calls stuck
  "In progress" closed (and nothing else), each login's own phone for the Call button, the
  do-not-call list (Call button refuses, old and new campaigns skip, "don't call me" on a call is
  remembered), live call pages refreshing, "To call back" with Done / Undo, notes, search by
  number in any form / name / message / note, customer history, alerts by email and webhook
  (also a broken webhook not breaking the call, no email header tricks, webhooks to this server's
  own addresses refused), closed days (no bookings, campaigns wait, test calls still go), adding and
  moving bookings (a full time leaves the booking as it was), "Remind tomorrow's customers", CSV
  downloads (Excel formulas made harmless), other businesses always blocked, and "go back" links
  that cannot send you to another site. On the real Asterisk: a staff softphone dialling 0 +
  number is saved in Calls with its result; a softphone of two businesses still calls but is not
  saved. A holiday on a real call: the "open hours" step went the closed way and the AI was told.
  Upgrade 004 tested on an older database (run twice), then all these checks on it.
- Call button (click to call): 83 checks: who may be called, the form and its checks (bad and
  foreign numbers, no staff number, CSRF, links back only to this site), what is sent to Asterisk,
  results saved from Asterisk's report (only for the right business, first report wins), Asterisk
  refusing or not running, Call back and Call myself buttons, other businesses blocked. Then the
  real Asterisk dialplan with a fake phone company: staff phone off, busy or not picking up; no
  trunk; customer busy; customer answering (shown the business number). Each result was reported
  once and no calls were left open. Upgrade 003 tested on an older database.
- Business isolation in the database.
- Test call in the browser: 40 checks with a fake call app (sound both ways, keypad, cut-in,
  AI hang-up and transfer, caller hang-up, closed tab, time limit, app down, no number, login and
  CSRF required), and real Chrome with a fake microphone.

**On a server (InstaBox, 4 CPUs, 8 GB RAM, no GPU, December 2026):** the Docker build, database,
real Whisper `small`, real Piper Tamil voice, real Ollama `qwen2.5:3b`, the dashboard over a
private HTTPS link, and browser test calls through it. Results:

- Whisper understood the Tamil caller sentences well.
- The AI starts answering about **2-5 s** after the caller stops (this includes the 0.8 s wait).
  Before two fixes made during this test, the first answer took 12-16 s (the AI now reads its
  instructions while the greeting plays), and short replies like "சரி, ரொம்ப நன்றி" were sometimes
  dropped so the AI went silent (Whisper's "not speech" limit is now 0.8).
- **The 3B AI model's Tamil is not good enough:** replies were often wrong or repeated, and it
  invented a price. `qwen3:4b-instruct` (now the default) is clearly better, especially with the
  business facts written in spoken Tamil.
- **Booking by voice with `qwen3:4b-instruct`**, a Tamil caller asking for "காலை பதினொரு மணி":
  the first tries booked 10:00, booked before the caller said yes, read out all 8 free times and
  took 8-17 s per answer. Now the code (not the AI) does the risky parts:
  - Tamil number words are understood (பதினொரு / பதினோரு / பதினூரு, பத்தரை = 10:30,
    நாலே கால் = 4:15 ...), and the time is added in digits to what the AI reads.
  - The booking tools speak ready-made Tamil sentences ("நாளை திங்கள்கிழமை, காலை 11 மணி,
    குமார் பெயரில் book பண்ணட்டுமா?"), at most 3 free times, and say clearly when a time is full.
  - A booking is only saved after the caller says yes to that exact read-back. A made-up name or a
    time in the name field is refused.
  - Booking turns now take **about 5-8 s** (the AI no longer thinks twice per booking turn).
  In 3 test calls in a row, all bookings were right, including one where 11:00 was full.

**Not yet tested:** real Asterisk with real phones (including the transfer ring, outbound calls
through ARI and the trunk config), a real SIP provider, and Caddy HTTPS with a domain. If anything fails, send me the output of
`docker compose logs app asterisk`.

## FAQ

**Can an AI answer business phone calls in Tamil?**
Yes. thunaivi listens with Whisper (Tamil speech to text), thinks with a local AI model through
Ollama, and speaks with a Piper Tamil voice. Callers can mix Tamil and English words, the way
people talk in Tamil Nadu.

**Is thunaivi free?**
Yes. The code is free and open source (MIT license), and it uses no paid AI APIs. You only pay for
your server (Oracle Cloud has a free one) and for the phone line.

**How do I connect my real business phone number?**
Two ways: a SIP trunk from a phone company (for example Plivo, which needs business papers such as
GST), or a 4G VoLTE GSM gateway box with your own mobile SIM (no GST needed). See
[Connect your real phone number](#connect-your-real-phone-number).

**Can it book appointments by phone?**
Yes. It checks free times, offers at most three, reads the booking back ("நாளை திங்கள்கிழமை,
காலை 11 மணி, குமார் பெயரில் book பண்ணட்டுமா?") and saves it only after the caller says yes. It
understands Tamil times such as "பதினொரு மணி" or "பத்தரை".

**Can it call my customers?**
Yes: appointment reminders, payment reminders (EMI, fees, rent), confirmations and feedback calls,
with retries and every answer saved. Follow TRAI rules: no promotional calls from a normal mobile
number.

**Can one server run many businesses?**
Yes. Each business has its own number, greeting, AI instructions, bookings and dashboard login, and
the database keeps each business's data separate.

**What server do I need?**
Linux with Docker, 4 CPU cores and 16-24 GB RAM for a small pilot (no GPU needed). A GPU makes
answers faster. Phone calls need UDP ports 5060 and 10000-10999 open.

**Does it work for clinics, salons, restaurants and shops?**
Yes. Bookings work for anything with time slots (doctor, stylist, technician, table), and each
business writes its own facts, prices and hours.

## Support thunaivi

thunaivi is free, and built and tested by a small team in Tamil Nadu.

**Our monthly goal:** keep one test server and one real Indian phone line running, so every
change is tested on real calls before it reaches you. Sponsorships also pay for tests on faster
servers (to cut the reply time) and for the time to build new features.

**How to give:**
- **Monthly or one-time, from anywhere:** [GitHub Sponsors](https://github.com/sponsors/sthunaivi-ai)
- **UPI (India), any amount:** `8870928840@yescred`. Add your name in the UPI note to be listed
  under Supporters.

<p><img src="docs/upi-qr.png" alt="Scan to donate via UPI: 8870928840@yescred" width="180"></p>

### Sponsor tiers

| Tier | Per month | You get |
|---|---|---|
| 🥇 **Gold** | $200 | Your logo near the top of this README and on the website, and a thank-you in release notes |
| 🥈 **Silver** | $50 | Your small logo in this README |
| 💜 **Supporter** | ₹1,000 / $12 | Your name and link in the supporters list |
| 🙏 **Friend** | ₹300 / $4 | Your name in the supporters list |

One-time gifts of any amount are welcome too.

**Sponsors**

| 🥇 Gold | 🥈 Silver |
|---|---|
| *Your logo here* | *Your logo here* |

A good fit for phone and SIP companies, cloud providers, Indian-language AI companies, and
software agencies that install thunaivi for their clients. **Companies:** email
[partha@thunaivi.io](mailto:partha@thunaivi.io) or
[fill in the sponsorship form](https://github.com/sthunaivi-ai/thunaivi-voice-ai/issues/new?template=sponsorship.yml).

**Supporters:** be the first!

### Want it set up for your business?

The software stays free. If you'd rather not set it up yourself, we can do it for you: install
it on your server, connect your phone line, and tune the Tamil replies for your shop or clinic.
This is paid work, and it funds thunaivi. Email [partha@thunaivi.io](mailto:partha@thunaivi.io)
or [fill in the setup form](https://github.com/sthunaivi-ai/thunaivi-voice-ai/issues/new?template=sponsorship.yml).

### Other ways to help

⭐ Star this repository, share it with a business owner who misses calls, report problems,
improve the Tamil replies, or read [CONTRIBUTING.md](CONTRIBUTING.md).

## About us

thunaivi (துணைவி, "helper") is a free, open-source, self-hosted AI voice agent and phone receptionist for any business. It answers calls 24/7, books appointments, transfers callers to staff, and runs automated reminder calls using Whisper, Ollama, Piper TTS, Pipecat, and Asterisk—with zero paid AI API fees and strong Tamil + multilingual support.

## License

thunaivi's own code is under the [MIT License](LICENSE). The programs, voice and AI models it
runs with keep their own licences: see [Licences](#licences).
