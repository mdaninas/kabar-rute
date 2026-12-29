# Kabar Rute

Kabar Rute ("route news" in Indonesian) helps riders of Transjakarta, Jakarta's public bus network, keep up with route changes. Enter an origin and a destination to see which routes no longer serve the trip, which ones are new, and how to get there now.

**Live site:** https://kabar-rute.nasution.online (in Indonesian)

<img src="docs/cek-perjalanan.png" width="700" alt="Trip page for Blok M to Tanah Abang. It says that route 1N no longer serves the trip and shows two ways to get there now.">

*Blok M to Tanah Abang. Route 1N was discontinued on July 1, 2026, so the page suggests taking 1P and then 9D.*

Kabar Rute is an independent project, not an official Transjakarta app.

## Features

- **Trip check.** Looks up a trip in the oldest and the newest route data, then shows what has changed and which buses to take now.
- **Stop history.** If the destination is left empty, the app searches for stops by name. Each stop has a page showing which routes were removed or added and when, followed by the routes that serve it now. There is also a [history of all stops](https://kabar-rute.nasution.online/riwayat).
- **Telegram alerts.** Riders can choose a stop and get a message when its routes change.
- **Changes backed by evidence.** The app finds changes by comparing versions of the route data, but shows a change only when a published source confirms it. Every change links to its source.
- **AI-assisted research.** In the local version, AI searches for and reads news about changes that have no evidence yet. Riders see its findings only after they pass automatic checks and are approved by hand.

<img src="docs/riwayat-halte.png" width="700" alt="Page for the Tosari 2 stop, with its history on the left and the five routes that serve it now on the right.">

*History of the Tosari 2 stop. Route 1N has not served it since July 1, 2026.*

## Built with

| Part | Technology |
|---|---|
| Web app | Python 3.13, FastAPI, Jinja2 |
| Database | PostgreSQL, accessed with psycopg 3 |
| News research | OpenAI API, Beautiful Soup |
| Alerts | Telegram Bot API |
| Hosting | Vercel, Neon |
| Local setup, tests, and linting | Docker Compose, pytest, Ruff |

The pages for riders are rendered on the server and contain no JavaScript.

## Running locally

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/), or another Docker installation that includes Compose.

1. Clone this repository:

   ```sh
   git clone https://github.com/mdaninas/kabar-rute.git
   cd kabar-rute
   ```

2. Start Docker and wait until it is ready.
3. Start the app:
   - On Windows, double-click `jalankan.bat`. The site opens in your browser when it is ready.
   - On other systems, or from a terminal, run `docker compose up --build`. When the terminal shows "Siap" (*Ready*), open http://localhost:8010.

The first start takes longer, because Docker downloads Python and PostgreSQL and the app then downloads the route data. To stop the app, press the stop button next to `kabar-rute` in Docker Desktop, or run `docker compose stop`.

If port 8010 is already in use, replace every `8010` in `compose.yaml` and `jalankan.bat` with another port.

### Enabling AI

AI is used to find news articles, read them, and record the route changes they report. The pages for riders work without it.

1. In the project folder, copy `.env.example` and name the copy `.env`.
2. Open `.env` in a text editor, and write your [OpenAI API key](https://platform.openai.com/api-keys) after `OPENAI_API_KEY=`.
3. Start the app again with `jalankan.bat` or `docker compose up --build`.
4. Open http://localhost:8010/berita, the news research page. [Adding evidence](#adding-evidence) explains how to use it.

The `.env` file is ignored by Git. Do not share its contents with anyone.

### Configuration

All settings are environment variables, and all of them are optional.

| Variable | Purpose | Default |
|---|---|---|
| `OPENAI_API_KEY` | Turns on the news research page. For the local version only | Not set |
| `OPENAI_MODEL` | OpenAI model that finds and reads articles | `gpt-6-luna` |
| `DATABASE_URL` | Connection string of the PostgreSQL database | `postgresql://kabar:kabar@localhost:5432/kabar_rute` |
| `EVIDENCE_PATH` | Location of the evidence file | `data/bukti.csv` |
| `APP_URL` | Address shown in the terminal when the local version is ready | `http://localhost:8000` |
| `TELEGRAM_TOKEN` | Turns on [Telegram alerts](#telegram-alerts). For the online version only | Not set |
| `VERCEL_PROJECT_PRODUCTION_URL` | Domain that the Telegram bot connects to and links to | Set by Vercel |

Only the first two are read from `.env`. In the local version, `compose.yaml` sets `DATABASE_URL` and `APP_URL`. On Vercel, connecting a Neon database sets `DATABASE_URL`.

### Tests and linting

```sh
docker compose run --rm web python -m pytest
docker compose run --rm web ruff check .
```

The tests use their own databases and never contact OpenAI or Telegram. [Ruff](https://docs.astral.sh/ruff/) checks the code for likely mistakes and inconsistent style. Its settings are in `ruff.toml`.

## Deployment

[Vercel](https://vercel.com) automatically deploys every push to the `main` branch. The data is stored in [Neon](https://neon.com), a PostgreSQL service that is connected through the Storage menu in Vercel. The live site uses the free plan of both.

The online version differs from the local one:

- The news research page, `/berita`, is not available, because it spends your OpenAI credit. Do not set `OPENAI_API_KEY` in Vercel.
- New route data is checked once a day, at around 10:00 a.m. Jakarta time (UTC+7). The local version checks every time it starts.
- Evidence saved locally appears online only after `data/bukti.csv` is pushed to GitHub.
- Telegram alerts are available only online.
- Vercel caches the pages it serves to keep the site fast. A page can therefore be up to a day out of date, and the home page up to a week.
- Every page is sent with security headers that block scripts, content from other websites, and attempts to display the site inside another one. They are set in `vercel.json`.
- Search engines are asked not to list the site until Transjakarta has given permission to use its data. The setting is `X-Robots-Tag` in `vercel.json`.

To deploy the app to another Vercel account:

1. Create a project from this repository, or from your fork of it, at https://vercel.com/new. The first deployment fails because there is no database yet.
2. In the Storage menu, create a Neon database in Washington, D.C. (`iad1`) and connect it to the project. If you choose another region, change `regions` in `vercel.json` to match, so that the app runs close to its data.
3. In the Deployments menu, open the failed deployment and select Redeploy.
4. To use your own domain, add it in Settings, then Domains, and create the DNS record that Vercel shows. When the site opens at the new address, select Redeploy again, so that the Telegram bot uses that address too.

### Telegram alerts

Riders choose a stop through the link on its page, or by sending its name to the bot. New changes at their stops are sent once a day, at around 10:00 a.m. Jakarta time.

- The bot sends the same changes that the website shows, which are only those backed by evidence. Changes that you confirm locally are therefore sent only after `data/bukti.csv` is pushed to GitHub.
- Changes that happened more than 30 days before the rider chose the stop are not sent.
- Each rider can choose up to 20 stops. Sending `/halte` to the bot lists the chosen stops and lets the rider remove any of them. Sending `/berhenti` removes them all.
- The app stores only the rider's chat ID, the chosen stops, and the times it needs to decide which changes to send. All of this is deleted if the rider blocks the bot.

To turn the alerts on:

1. In Telegram, open [BotFather](https://t.me/BotFather), send `/newbot`, and follow the instructions until you receive a token.
2. In Vercel, open Settings, then Environment Variables. Save the token as `TELEGRAM_TOKEN`, for Production only.
3. In the Deployments menu, select Redeploy on the latest deployment. The app then connects the bot to the site automatically.

The token works like a password, so never share it. If it leaks, send `/revoke` to BotFather to get a new one, then repeat steps 2 and 3.

## How it works

The app loads successive versions of Transjakarta's route data, compares each version with the next, and matches the differences with the evidence in `data/bukti.csv`. Changes without evidence stay in the database but are not shown, because a difference can come from a cleanup of the data rather than a real change in service.

As of December 28, 2026, the app covers 10 versions of the data, from March 14 to November 21, 2026, and has found 1,711 changes between them. At 310 stops, at least one change is backed by evidence, while 130 routes still have routing changes without it.

| Stage | File | Purpose |
|---|---|---|
| 1 to 3 | `app/prepare.py` | Runs the first three stages when the app starts, and again when newer data is found |
| 1 | `app/feeds.py` | Downloads the route data and looks for newer versions |
| | `app/load.py` | Loads the data into PostgreSQL |
| 2 | `app/compare.py` | Finds the differences between each version and the next |
| 3 | `app/evidence.py` | Matches the changes with the evidence in `data/bukti.csv` |
| 4 | `app/web.py`, `app/news.py` | Show the changes on the website |
| 5 | `app/article.py` | Opens a news article and extracts its text and publication date |
| | `app/reader.py` | Uses AI to read the article and record the changes it reports |
| | `app/checker.py` | Checks what the AI recorded and rejects anything that does not match |
| | `app/editor.py` | Provides the page for finding articles and approving what AI found |
| 6 | `app/places.py` | Finds stops by name, including abbreviated and misspelled names |
| | `app/network.py` | Finds buses from one place to another, with up to three transfers |
| | `app/journey.py` | Compares the trip in the old and the new data, then matches it with the evidence |
| 7 | `app/history.py` | Builds the timelines for each stop and for all stops |
| 8 | `app/finder.py` | Searches for news about changed routes that have no evidence yet |
| | `app/inbox.py` | Stores findings that passed the checks until you approve them |
| 9 | `index.py`, `vercel.json` | Entry point and settings of the online version |
| | `app/laptop.py` | Entry point of the local version, which adds the `/berita` page |
| 10 | `app/telegram.py` | Communicates with Telegram and connects the bot to the site |
| | `app/bot.py` | Answers messages to the bot: finding, choosing, and removing stops |
| | `app/alerts.py` | Sends new changes to the riders who chose the affected stops |

Three more files are shared by several stages: `app/db.py` connects to the database, `app/pages.py` renders the HTML templates, and `app/text.py` formats dates, lists, and names. The comments in the code are in Indonesian and refer to the stages as *Tahap*.

### How the trip check chooses a route

- The app also considers other stops within 300 meters, or within 500 meters between two BRT stations. If a stop's name differs from the one entered, its distance is shown.
- Direct routes come first. Trips with transfers are added when there is no direct route, or when the direct ones run only at certain times. An extra transfer is suggested only if it makes the trip much shorter.
- Replacement routes named in the news are listed first, unless they are too much of a detour.
- Routes that run only at certain times or on certain days are labeled. Royaltrans, which must be booked in advance, and Bus Wisata, the sightseeing buses, are not suggested for trips with transfers.
- Travel times are not shown, because the times in the route data are not actual running times.

### How the history dates a change

- If the source gives a date, that date is used.
- Otherwise, the history gives the period between the two data versions around the change, for example "Between July 28 and October 31, 2026".
- A route can change several times, while an article covers only one event. Evidence is therefore matched only with the change closest to it in time.
- Routes that disappeared and later came back, or the other way around, are described with the Indonesian word *sempat* ("for a while").

### Project structure

```text
app/              Application code, listed above
  templates/      HTML templates
  static/         Stylesheet, typeface, and logo
data/bukti.csv    Evidence for the changes
db/schema.sql     Tables for the route data and the changes, rebuilt when this file changes
db/inbox.sql      Tables that must be kept, such as the stops chosen by riders
docs/             Screenshots in this README
tests/            Tests
compose.yaml      Local version: the app and its database
Dockerfile        Image for the local version
jalankan.bat      Starts the local version on Windows
index.py          Entry point on Vercel
vercel.json       Settings for Vercel
```

### When something goes wrong

- **Route data.** New data is loaded and tried out in a single transaction. If it is incomplete, or refers to stops that it does not contain, nothing is saved and the app keeps using the previous version.
- **Database.** If the database cannot be reached, visitors see a short explanation after about 10 seconds. The site recovers by itself when the database is back.
- **Telegram.** If a message cannot be sent to one rider, the other riders still receive theirs. The app tries again the next day.
- **News articles.** An article is opened only if the website allows it. Permission is checked again whenever a link redirects to another address. If it cannot be checked, the article is not opened.
- **Evidence.** If `data/bukti.csv` contains a mistake, such as an unknown value or a date in another format, the app does not start. The message in the terminal names the line and the column.

## Adding evidence

Open http://localhost:8010/berita. There are two ways to provide an article, and both use your OpenAI credit:

- **Search for it.** Select "Cari sekarang" (*Search now*). AI then looks for news about 10 routes that changed in the data but have no evidence yet, at a cost of about US$0.30 at most. To repeat the search once a day while the app is running, select "Cari sendiri tiap hari" (*Search every day*). This is off by default.
- **Paste it.** Paste the link to an article, then select "Baca beritanya" (*Read the article*).

AI records the route, date, replacement, and stops named in the article, along with a supporting quote. The app then checks that:

- the quote really appears in the article
- the route exists in the data, along with a change that has not been recorded yet
- an opening in the article matches an addition in the data, and a closure matches a removal
- the stops named in the article also changed in the data
- the date, the replacement routes, and every number in the title are written in the article
- the date falls within the period covered by the data, and no more than 60 days from the change in the data
- the date is no more than 90 days after the article was published

Findings that pass every check wait for your approval on the same page. You can see the text that riders will read and the stops where it will appear, then select "Simpan kabar ini" (*Save*) or "Buang" (*Discard*). Saved findings are added to `data/bukti.csv`. If even one check fails, the finding cannot be saved, and the page shows why.

Each route is searched only once, unless it changes again in newer data.

Websites that do not allow AI to read their content are skipped. As of December 28, 2026, examples include Kompas and ANTARA. The app looks for such restrictions in the website's `robots.txt` and in the text of the article page. The same story is usually available on another website.

### Editing the evidence file

You can also edit `data/bukti.csv` yourself. Use a text editor such as VS Code rather than Excel, which can change the date format. Then run `jalankan.bat` again, or `docker compose restart web`.

| Column | Content |
|---|---|
| `jenis_objek` | `rute` (route) or `halte` (stop) |
| `objek_id` | Route code such as `1N`, or stop ID such as `B05774P`. The stop ID appears in the address of the stop's page |
| `tentang` | What the source is about: `jalur` (where a route runs, including openings and closures), `nama` (name), or `tarif` (fare) |
| `hanya_halte` | IDs of the stops named in the source, separated by spaces. Leave empty if the change applies to the whole route |
| `judul` | Short explanation shown on the page |
| `verdict` | Shown to riders: `real` (an actual change) and `seasonal` (a route that runs only at certain times of the year). Not shown: `late_data` (an old change that reached the data late), `name_only` (only the spelling of a name changed), and `data_fix` (a change in the data only) |
| `berlaku_sejak` | Date the change took effect, such as `2026-07-01`. Optional |
| `versi_data` | Date of the first data version that contains the change, such as `2026-07-28`. If empty, the version closest to `berlaku_sejak` is used, or the newest one if that is empty too |
| `pengganti` | Replacement route or stop, written for riders. Optional |
| `rute_pengganti` | Codes of the replacement routes, separated by spaces. Used to check whether a replacement serves the stop |
| `sumber_url` | Link to the article or announcement. Required if the change is shown to riders |

## Data and credits

The route data belongs to Transjakarta and is in [GTFS](https://gtfs.org) format. The app downloads it from [Mobility Database](https://mobilitydatabase.org/feeds/gtfs/mdb-1909), which keeps every version. The first ten versions are listed in `app/feeds.py`, and newer ones are found automatically. The more versions there are, the more precise the dates in the history. A new version is rejected if its content shrinks by more than a fifth, because it may be incomplete, or if its buses pass stops that are not in the data.

Downloaded ZIP files are kept in the `data` folder and named after the date of the data, such as `2026-03-14.zip`. They are not included in this repository, because it is unclear whether they may be redistributed.

The website uses the [Plus Jakarta Sans](https://github.com/tokotype/PlusJakartaSans) typeface. Its license is in `app/static/plus-jakarta-sans-LICENSE.txt`.
