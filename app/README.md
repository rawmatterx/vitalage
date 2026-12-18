# VitalAge web app (customer beta)

**Customer beta (Dec 2026):** anyone can sign up with their email (a 6-digit
code, no password). A one-screen Setup asks them to agree to the terms, offers
an optional research tick box, and asks for date of birth, sex and smoking.
Signed-in people get a Home dashboard (latest internal age, VitalAge, pace,
trend chart, next step) and a bottom tab bar: Home, Trends, Add test, Band,
Account. Only people who ticked the research box (or joined the original
invite-only pilot) are in the de-identified export. The design comes from the
Figma file "Vitalage beta redesign"; fonts are served by the app itself
(`core/static/core/fonts/`, SIL Open Font License). The pilot notes below
still describe how the data is stored.

This folder is the web app for the VitalAge pilot study. It is built with
[Django](https://www.djangoproject.com/), a Python web framework, and it
reuses the science code in `../phenoage/` unchanged.

**Status: all 6 MVP milestones are built.** People join through a personal email invite,
sign in with a 6-digit emailed code (no passwords), agree to the consent text
and fill in About you. They can then save blood reports, see their History
(internal age per test, VitalAge where band data covers the test, and pace of
aging once there are 3 full tests over a year), upload fitness band data, and
on My data download everything, change their contact choice, withdraw, or
delete their account. Milestone 5 adds the DNA test screen, a pilot checklist
(full blood report, 30 days of band data around it, and a DNA test within 30
days, for the first visit and the 12-month repeat), a one-page PDF summary on
each result, and a reminder email for the 12-month repeat. Milestone 6 adds
the coordinator dashboard (invite people, see counts and which steps each
study code has done, with no health values or participants' emails) and the
de-identified export for the analyst. Sign-in, consent and My data screens work in English
and Bengali; the report, history and band screens are English only so far.

How dates are kept: the first saved blood test's date is the person's
"anchor", stored encrypted with their identity. The research store saves
every date as days since that anchor, so it never holds a calendar date. Band
uploads are read on the server and only 30-day medians are kept; the daily
values and the file are not stored. The lab PDF is still read on the phone
and never uploaded.

**Before real participants:** the consent text and all Bengali text are
drafts. The ethics committee approves the English; a native speaker reviews
and back-translates the Bengali. See "Consent text" below.

## Run it on your laptop

From the repository folder (the one that contains `app/` and `phenoage/`):

```bash
python3 -m venv .venv                 # make a private Python just for this project
source .venv/bin/activate             # Windows: .venv\Scripts\activate
pip install -r app/requirements.txt   # install Django and friends

export DJANGO_DEBUG=1                 # Windows: set DJANGO_DEBUG=1
python app/manage.py migrate          # create the local database (a file, app/db.sqlite3)
python app/manage.py runserver        # start the app
```

Open http://127.0.0.1:8000 in your browser. You should see internal age
**61.8 (+3.8 yrs)** for the example 58-year-old, the same number the README's
command-line example prints.

To go through the screens as a participant, invite yourself. Open a second
terminal (same folder, run `source .venv/bin/activate` and
`export DJANGO_DEBUG=1` again) and type:

```bash
python app/manage.py invite you@example.com          # or add --lang bn for Bengali
```

On a laptop no email is really sent: the email is printed in the first
terminal (the one running `runserver`), and the link is also printed by the
command. Open the link, press Start, read the consent text, and fill in About
you. To sign in again later, use **Sign in**: the 6-digit code also appears in
the runserver terminal. Then pick `examples/sample_lab_report.pdf` to try the
blood report screens, `examples/band_sample.csv` on the Band screen, and a
made-up DunedinPACE value such as 0.92 on the DNA screen.

To see the coordinator dashboard (http://127.0.0.1:8000/coordinator/), make
yourself the coordinator with `python app/manage.py createcoordinator you@example.com`,
then sign in with that email (the code appears in the runserver terminal).

To use the admin pages (http://127.0.0.1:8000/admin/), make an admin account
with `python app/manage.py createadmin you@example.com`. Admins use a password;
participants never do.

Stop the app with Ctrl+C.

## Run the tests

```bash
DJANGO_DEBUG=1 python app/manage.py test identity core coordinator   # web app tests
python -m unittest                                # science package tests (unchanged)
```

## What is in this folder

| Path | What it is |
| --- | --- |
| `manage.py` | Django's helper: `runserver`, `test`, `migrate` |
| `requirements.txt` | The packages the app needs |
| `vitalage_site/settings.py` | All settings. Secrets come from environment variables, never from the code |
| `vitalage_site/urls.py` | Which web address shows which page |
| `core/views.py` | The code behind each page |
| `core/forms.py` | The Add report form and its checks |
| `core/science.py` | Calls the phenoage package and shapes results for the pages |
| `core/static/core/report-reader.js` | Reads a PDF or CSV in the browser (copied from `web/vitalage.html`; change both together) |
| `core/static/core/vendor/pdfjs-3.11.174/` | Mozilla's pdf.js (Apache 2.0), served by the app so no outside site sees report use |
| `core/templates/core/` | The HTML of each page |
| `core/records.py` | Saves reports and band months; builds History and the My data download |
| `core/tests.py` | Tests for the report, history and band pages |
| `core/pdf.py` | The one-page PDF summary of a result (no name or email on it) |
| `identity/management/commands/send_reminders.py` | The daily 12-month reminder emails |
| `coordinator/` | Screens 12 and 13: the dashboard and the export |
| `coordinator/export.py` | Builds the export in the vitalage-pilot-v1 format (one record per participant, as `python -m phenoage.pilot` makes) |
| `identity/management/commands/createcoordinator.py` | Makes an account the study coordinator |
| `identity/privacy.py` | Withdraw (deletes every research row) and delete account |
| `identity/` | The identity store: accounts, invites, sign-in codes, consent, audit log. Emails and birth dates are encrypted |
| `identity/views.py` | Welcome, Sign in, Consent and About you screens |
| `identity/management/commands/` | `invite` and `createadmin` commands |
| `identity/migrations/0002_draft_consent_text.py` | The first DRAFT consent text, English and Bengali |
| `research/` | The research store. People appear only as a random code, with birth year, sex, smoking, blood tests, markers, results and monthly band medians. Dates are days since the anchor |
| `locale/bn/LC_MESSAGES/django.po` | Bengali screen and email text (draft translation) |
| `scripts/compile_translations.py` | Turns the `.po` file into the `.mo` file Django reads |
| `payments/` | Plus and Family plans paid through Razorpay: checkout, cancel, webhook. Prices are in `payments/plans.py` |

## Put it online (Render, free plan)

The file `render.yaml` in the repository folder tells [Render](https://render.com)
how to build and start the app, and creates a PostgreSQL database for it.

1. Sign in to Render with your GitHub account.
2. Click **New**, then **Blueprint**, and pick the `vitalage` repository.
3. Render reads `render.yaml`, creates the app and the database, and gives you
   a web address like `https://vitalage.onrender.com`.

Things to know about the free plan:

- The app goes to sleep after about 15 minutes without visitors, so the first
  page after a break takes up to a minute to load.
- The free database is deleted after about 30 days. That is fine now, since
  no real participant data should be in it yet. Move to a paid database (about 7 US dollars a month)
  before any real participant data goes in.
- The server is outside India. Ask the ethics committee whether that is
  acceptable before the pilot starts (see the MVP plan's privacy checklist).

These limits are from Render's pricing page as we understand it; check it
before relying on them.

## Settings (environment variables)

| Name | Laptop | Server |
| --- | --- | --- |
| `DJANGO_DEBUG` | `1` | not set (debug off) |
| `DJANGO_SECRET_KEY` | not needed | a long random string (Render makes one) |
| `DJANGO_ALLOWED_HOSTS` | not needed | your web address, if not on Render |
| `DATABASE_URL` | not needed (uses SQLite) | the PostgreSQL address (Render fills it in) |
| `VITALAGE_FIELD_KEY` | not needed | a long random string (Render makes one). **Never change or lose it**: emails and birth dates encrypted with it could not be read again |
| `VITALAGE_SITE_URL` | not needed | the app's web address, used in invite links (Render fills it in) |
| `EMAIL_HOST`, `EMAIL_PORT` | not set (emails print in the terminal) | the email service's SMTP address and port |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | not set | the email service's SMTP login |
| `DEFAULT_FROM_EMAIL` | not set | the sender, like `VitalAge <study@yourdomain.in>` |

| `ADVISOR_PROVIDER` | not set (guide off) | `vertex` to turn on the AI report guide with Gemini on Google Cloud (see below) |
| `GEMINI_API_KEY` | not set | the Google Cloud API key for the guide. **Only in the host's settings, never in the code** |
| `ADVISOR_NAME`, `GEMINI_MODEL`, `ADVISOR_DAILY_LIMIT`, `ADVISOR_MONTHLY_LIMIT` | not set | optional: the guide's name (default Nadi), model (default `gemini-3.8-flash`), explanations per person per day (default 10), new explanations for the whole site per month (default 1000) |
| `ADVISOR_CHAT_DAILY_LIMIT`, `ADVISOR_CHAT_MONTHLY_LIMIT` | not set | optional: Nadi chat answers per person per 24 hours (default 20), and for the whole site per month (default 1500; 0 stops the chat) |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | not set (payments off) | the Razorpay API key pair (see "Payments" below). **Secret only in the host's settings** |
| `RAZORPAY_WEBHOOK_SECRET` | not set | the secret you type when adding the webhook in Razorpay |
| `PAYMENTS_LIVE` | not set | `1` only when you are ready to take real money with a `rzp_live_` key |

## The AI report guide

An optional helper on the Result page that explains a report in plain words,
with everyday steps and questions for the doctor. All of it is in
`core/advisor.py`.

- **Off until you set `ADVISOR_PROVIDER`.** With it off, nothing changes.
- **Each person turns it on themselves**, on its own consent screen
  (`/guide/`), separate from research. Nothing is sent to Google before that.
  Turning it off in Account and privacy deletes the explanations.
- **What is sent:** marker values, units and usual ranges, age to one decimal,
  sex, smoking, fasting and the Vitalage results. Never a name, email, birth
  date or test date.
- **Made once per report** and kept, so re-opening a result costs nothing.
  New reports are explained as soon as they are saved.
- **Paid from Google Cloud credit.** Use `ADVISOR_PROVIDER=vertex` (Gemini on
  Google Cloud). Google Cloud credits pay for Google's own Gemini models
  there; they do not pay for partner models such as Claude, or for the
  separate AI Studio Gemini API (`gemini`). Check which services your credit
  covers in the Google Cloud console under Billing, then Credits.
- **Cost guess** (Google Cloud price list, Dec 2026, about 1,500 tokens in and
  3,000 out per report): about $0.012 a report with `gemini-3.8-flash` until
  Dec 31, 2026, then about $0.025 (its standard price); about $0.008 with
  `gemini-3.5-flash-lite`. So $50 of credit is roughly 2,000 reports with
  `gemini-3.8-flash`.
- **Keeping within the credit:** `ADVISOR_MONTHLY_LIMIT` (default 1000) stops
  new explanations for everyone once that many were made this month; old ones
  still show. Also set a budget alert on the billing account, because Google
  charges the card once the credit is used up.
- **The AI never decides urgency.** "Please see a doctor soon" appears only
  when a value passes the fixed limits in `SEE_DOCTOR_LIMITS`
  (`core/advisor.py`), so the guide stays educational, as Google's terms for
  Gemini on Google Cloud require (it may not be used "as a substitute for
  professional medical advice"). The limits are for the doctor running
  Vitalage to confirm.
- **Turning it on (Google Cloud console):** on the project linked to the
  billing account that holds the credit, enable the Vertex AI API, create an
  API key for it, then in Vercel set `ADVISOR_PROVIDER=vertex` and
  `GEMINI_API_KEY` to that key, and redeploy.
- **Ask Nadi on every page (`core/chat.py`):** members who turned Nadi on
  get an "Ask Nadi" button on every page that opens a chat for general health
  questions, markers, results and how to use the app. It never diagnoses,
  checks symptoms or advises on medicines. Two fixed rules sit outside the AI:
  a question about ending one's life gets a fixed Tele-MANAS (14416) and 112
  message and is not sent to Google; a question naming an emergency sign
  (chest pain, can't breathe...) gets a fixed "call 112" note. The latest
  report is added only when the person ticks "Use my latest report".
  Vitalage keeps no chat text: it lives in the browser tab. Signed-out
  visitors only see an invitation to sign in. About $0.009 an answer at
  January prices, so the default 1,500 a month is about $14.
- **Swapping the model:** `ADVISOR_PROVIDER=local` with `ADVISOR_LOCAL_URL`
  talks to any OpenAI-style server on your own machine, such as MedGemma
  running on Ollama or vLLM. `stub` gives a fixed test reply.

## Payments (Razorpay)

Plus (₹199 a month) can be bought on the Billing page once Razorpay keys are
set. Family (₹499 a month) shows "Coming soon" until adding family members
to one account is built; switch it on in `payments/plans.py`. Nothing in the
app is locked for people who do not pay: the beta stays free.

How it works: the person presses **Choose Plus**, the app makes a monthly
subscription at Razorpay and opens Razorpay's Checkout, where they pay the
first month by UPI (and set up UPI AutoPay) or by card. Razorpay then charges
each month and tells the app through the webhook. Vitalage never sees card or
UPI details. People cancel on the Billing page and keep the plan to the end
of the month they paid for. Deleting an account cancels its plan at once.

To switch it on:

1. Make a Razorpay account. Test mode works before the business checks (KYC)
   are done.
2. In the Razorpay Dashboard, in **Test mode**: Account & Settings, then API
   keys: generate a key. Turn on **Flash Checkout** under Checkout features
   (Razorpay's docs say Subscriptions need it).
3. Webhooks: add `https://YOUR-SITE/billing/webhook/razorpay/`, make up a
   secret, and tick the `subscription.*` events.
4. In Vercel, Settings, Environment Variables, add `RAZORPAY_KEY_ID`,
   `RAZORPAY_KEY_SECRET` and `RAZORPAY_WEBHOOK_SECRET`, then redeploy.
5. The database needs the payments tables: run `python app/manage.py migrate`
   against it once (Vercel does not run migrations). Do this before step 4's
   keys take effect: with payments off the app never reads these tables, so
   merging the code first is safe.

Test with Razorpay's test cards (for example 4718 6091 0820 4366, any future
date, any CVV) and, in the Dashboard, a subscription's **Charge this now**
button to fake the next month's charge or a failed one.

Going live: after KYC, make live keys and a live webhook (live mode has its
own), put the `rzp_live_` keys in Vercel, and add `PAYMENTS_LIVE=1`. A live key
without `PAYMENTS_LIVE=1` keeps payments off.

## Sending real emails

Sign-in codes are sent with [Resend](https://resend.com/) over SMTP:

- `EMAIL_HOST`: `smtp.resend.com`
- `EMAIL_PORT`: `2587` (Render's free plan blocks outgoing ports 25, 465 and
  587, so the usual 587 hangs there)
- `EMAIL_HOST_USER`: `resend`
- `EMAIL_HOST_PASSWORD`: your Resend API key
- `DEFAULT_FROM_EMAIL`: like `VitalAge <no-reply@yourdomain.in>`. Resend only
  sends to other people from a domain you have verified in Resend.

Type the API key into the Render or Vercel dashboard yourself. With
`EMAIL_HOST` unset, emails are printed in the server log instead. If sending
fails, the sign-in page says so and asks the person to try again later.

## 12-month reminder emails

`python app/manage.py send_reminders` emails everyone whose 12-month repeat is
due within 30 days, once each. It only emails people who are still in the
study, ticked "contact me about follow-up", and have not done the repeat yet.
Add `--dry-run` to only count who is due.

It needs to run once a day. On a laptop you can run it by hand. On Render, a
Cron Job service can run it daily (`python app/manage.py send_reminders`,
same environment variables as the web app); as we understand it, cron jobs
are not on the free plan, so check Render's pricing first. Nobody is due for a
year after the first participant's first test, so this can wait.

## The export for the analyst

On **Export**, the coordinator downloads one JSON file: a list with one
vitalage-pilot-v1 record per enrolled participant, the same shape
`python -m phenoage.pilot` writes, so the analysis code reads it unchanged.
It has the random study code, birth year, sex, smoking, band model, blood
markers in standard units, monthly band medians, DNA results and the VitalAge
outputs; every date is days since the first blood test. No names, emails,
birth dates or calendar dates. People who withdrew are not in it. Every
download is written to the audit log.

Two small differences from the command-line tool, because the app keeps only
monthly band medians: VitalAge for a test uses the band month that contains
the test, and band blocks are counted from the person's first saved test.

## Consent text

The first consent text is added by `identity/migrations/0002_draft_consent_text.py`
as version `0.1-draft`. It is marked as a draft, so the consent screen shows a
yellow "Draft wording" warning, and it still has `[square bracket]` gaps (cost,
hosting company, contacts). When the ethics committee approves the wording, add
it in the admin pages as a new Consent version (one for English, one for
Bengali), with **Is draft** off and the approval number in **Ethics ref**. A
consent version cannot be changed once someone has agreed to it; make a new
version instead.

## Translations

Screen and email text is written in English in the code and templates. The
Bengali lines are in `locale/bn/LC_MESSAGES/django.po`. After changing it:

```bash
pip install -r app/requirements-dev.txt
python app/scripts/compile_translations.py
```

A test fails if a new English line on the sign-in or consent screens has no
Bengali line. The blood report screens are still English only.

## If you already put milestone 1 or 2 online

Milestone 3 changes how accounts are stored, which an existing database cannot
switch to. On Render, delete the `vitalage-db` database and sync the Blueprint
again so a fresh one is made. Nothing real is lost: no participant data was
saved before this milestone.
