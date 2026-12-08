# Project: bosbos-cat-finder (Comprehensive Shelter Scraping & Animal Discovery)

## Architecture
- **Data Ingestion (`scraper/`)**: 15 modular scrapers for Calgary & surrounding area shelters adhering to a unified 15-key schema contract:
  - **Calgary Metro (9)**: `meow_scraper.py` (MEOW Foundation + Regal Cat Café), `chs_scraper.py` (Calgary Humane Society), `calgary_scraper.py` (City of Calgary Animal Services), `aarcs_scraper.py` (AARCS Safe Haven & Foster Network), `pawsitive_scraper.py` (Pawsitive Match Rescue Foundation), `arf_scraper.py` (ARF Alberta), `frfa_scraper.py` (FRFA), `furball_scraper.py` (Furball Force Animal Rescue), `cars_scraper.py` (Calgary Animal Rescue Society).
  - **Nearby Regional (6)**: `cochrane_scraper.py` (Cochrane & Area Humane Society, ~15–20 min W), `tailstotell_scraper.py` (Tails to Tell Animal Rescue Shelter, Crossfield, ~25 min N), `heavencanwait_scraper.py` (Heaven Can Wait Animal Rescue Foundation, High River, ~35 min S), `happycat_scraper.py` (Happy Cat Sanctuary Society of Alberta, Strathmore, ~35 min E), `wildrose_scraper.py` (Wild Rose Humane Society, Didsbury, ~45 min N), `bowvalley_scraper.py` (Bow Valley SPCA, Canmore, ~55 min W).
- **Ranking Engine (`scraper/ranker.py`)**: Parses ages (`weeks`/`months`/`days`/`years`), enforces female kittens <= 20.5 weeks, and computes Bosbos score (0–100) across Youth (40 pts), Bright/White Coat Palette (40 pts true bright white/cream/point vs 30 pts minor white markings/bicolor/pastel/calico vs 10 pts standard), and Cute Temperament Traits (20 pts).
- **Persistence & Export (`scraper/database.py`)**: SQLite storage (`data/bosbos.db`) tracking all scraped adoptable cats with immutable `first_seen`, `last_seen`, `is_new_today`, `likes_count`, and per-shelter `adopted` lifecycle transitions; migrates legacy `CLGR-*` IDs to lowercase `clgr_*`; exports active Bosbos candidates sorted strictly by `bosbos_score DESC, age_weeks ASC` to `public/data/cats.json` with `updated_at`, `updated_at_calgary`, and `updated_at_central` (`America/Chicago`).
- **Master Pipeline (`scrape_and_update.py`)**: Runs all 15 scrapers concurrently via `concurrent.futures.ThreadPoolExecutor(max_workers=6)` with per-scraper `try/except` isolation and deterministic shelter ordering, deduplicates by `id`, scores/sorts candidates, updates DB + JSON, and prints the 15-shelter ingestion summary and candidate shortlist with `First Seen` dates.
- **Automated Schedule (`.github/workflows/daily_scrape.yml`)**: Runs daily at **6:00 AM Central Time (12:00 UTC CST)** via cron (`0 12 * * *`), commits updated data, and deploys to GitHub Pages / Firebase Hosting.
- **Frontend (`public/`)**: Responsive web application (`index.html`, `app.js`, `styles.css`, `shelters.html`) defaulting to **Newest First** sorting (`first_seen DESC`), with "New Since Last Visit" unseen tracking (`bosbos_seen_ids` in `localStorage`), `NEW`/`UNSEEN`/`Pending` badges, `"Added X ago"` freshness labels, Central Time timestamps, 3-bar Bosbos Score Breakdown modal, friend voting/sharing, and a 15-shelter regional fee comparison guide.

## Code Layout
```
/home/antigravity/Nahossai/bosbos-cat-finder/
├── .github/workflows/
│   └── daily_scrape.yml        # Daily 6:00 AM CT (12:00 UTC CST) GitHub Actions workflow
├── scrape_and_update.py        # Concurrent 15-shelter master ingestion & reporting pipeline
├── scraper/
│   ├── meow_scraper.py         # MEOW Foundation + Regal Cat Café (Calgary)
│   ├── chs_scraper.py          # Calgary Humane Society (PetPress paginated + unavailable filter)
│   ├── cochrane_scraper.py     # Cochrane & Area Humane Society (~15–20 min W, Webflow paginated)
│   ├── calgary_scraper.py      # City of Calgary Animal Services (24PetConnect)
│   ├── pawsitive_scraper.py    # Pawsitive Match Rescue Foundation (Wix CMS)
│   ├── arf_scraper.py          # ARF Alberta (WordPress REST API)
│   ├── frfa_scraper.py         # Feline Rescue Foundation of Alberta (WordPress & DOB parser)
│   ├── aarcs_scraper.py        # AARCS (live listing + concurrent /animal/<id>/ detail pages)
│   ├── furball_scraper.py      # Furball Force Animal Rescue (Calgary, Wix warmup JSON)
│   ├── cars_scraper.py         # Calgary Animal Rescue Society (CARS, Petango + authkey details)
│   ├── tailstotell_scraper.py  # Tails to Tell (Crossfield ~25 min N, 24PetConnect PP3482)
│   ├── wildrose_scraper.py     # Wild Rose Humane Society (Didsbury ~45 min N, Wix warmup JSON)
│   ├── bowvalley_scraper.py    # Bow Valley SPCA (Canmore ~55 min W, HTML list + detail pages)
│   ├── heavencanwait_scraper.py# Heaven Can Wait (High River ~35 min S, Wix Stores + dog filter)
│   ├── happycat_scraper.py     # Happy Cat Sanctuary (Strathmore ~35 min E, Wix profile scraper)
│   ├── ranker.py               # Age parsing & Bosbos scoring logic (with minor-white guard)
│   └── database.py             # SQLite storage, CLGR migration & Central Time JSON exporter
├── data/
│   └── bosbos.db               # SQLite database
├── public/
│   ├── data/
│   │   └── cats.json           # JSON export consumed by UI (bosbos_score DESC, age_weeks ASC)
│   ├── index.html              # Main daily shortlist dashboard (Newest First default)
│   ├── app.js                  # Client filtering, newest/unseen tracking, modal, cloud voting
│   ├── styles.css              # Editorial design system
│   └── shelters.html           # 15-shelter directory, region tabs & fee-to-value guide
└── tests/
    ├── test_ranker.py          # Unit tests for scoring & parsing
    ├── test_scrapers.py        # Live scraper schema tests
    ├── test_e2e_pipeline.py    # Tiers 1–4 E2E pipeline integration tests
    ├── test_pipeline_invariants.py # DB idempotency, lifecycle & sort invariants
    └── test_adversarial_stress.py  # Tier 5 adversarial & fault-injection tests
```

## Feature Inventory
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| 1 | Cochrane Pagination & Filter | Multi-page Webflow CMS scraping (`?929163d6_page=1..6`) and adopted filtering | M1 | Survey (Explorer 1 & 2) |
| 2 | CHS Pagination & Availability | Iterative `?pg=` handling, cache-busting, and `"no longer available"`/`"has been adopted"` exclusion | M1 | Survey (Explorer 2) |
| 3 | MEOW & Regal Cat Café | Ingest MEOW Foundation main centre + Regal Cat Café partner adoptables | M1 | Survey (Explorer 2) |
| 4 | Calgary Municipal & Foster Rescues | Scrapers for City of Calgary (`clgr_*`), Pawsitive Match, ARF Alberta, FRFA (DOB relative age), and live AARCS detail pages | M2–M3 | Survey (Explorer 1 & 3) |
| 5 | 7 New Calgary & Regional Shelters | Added Furball Force, CARS, Tails to Tell (Crossfield), Heaven Can Wait (High River), Happy Cat Sanctuary (Strathmore), Wild Rose Humane (Didsbury), and Bow Valley SPCA (Canmore) | M6 | Regional Expansion |
| 6 | Minor White Coat Guard | Distinguish minor white markings/dark bicolor (`30` pts Pastel/Calico/Light Mix) from true bright white/cream/point (`40` pts) in `ranker.py` | M6 | Ranking Refinement |
| 7 | Concurrent 15-Shelter Pipeline | `scrape_and_update.py` runs all 15 scrapers via `ThreadPoolExecutor(max_workers=6)` with per-scraper isolation and `First Seen` shortlist reporting | M6 | Pipeline Integration |
| 8 | Daily 6:00 AM CT Schedule & Export | `.github/workflows/daily_scrape.yml` runs at `0 12 * * *` (6:00 AM CT / 12:00 UTC CST); `database.py` exports `updated_at_central` + migrates legacy `CLGR-*` IDs | M6 | Schedule & DB |
| 9 | Newest First UI & Unseen Tracking | Frontend defaults to **Newest First** (`first_seen DESC`), adds `New Since Last Visit` unseen banner/tab (`bosbos_seen_ids`), Central Time timestamps, 15-shelter dropdown, and regional `shelters.html` comparison guide | M6 | Frontend UX |
| 10 | Verification & Hardening Suites | E2E (Tiers 1–4), pipeline invariants, and adversarial stress (Tier 5) test suites | M5 | Project Pattern |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| E2E | E2E Testing Track | Requirement-driven test suite (Tiers 1–4), harness, validation | none | DONE |
| 1 | Existing Scrapers Audit & Fixes | Cochrane pagination, CHS cache/pagination/status, MEOW satellite | none | DONE |
| 2 | New Shelters - Tier 1 | City of Calgary Animal Services (24PetConnect), Pawsitive Match | none | DONE |
| 3 | New Shelters - Tier 2 | ARF Alberta, FRFA, AARCS detail scraping | none | DONE |
| 4 | Pipeline & Storage Integration | Database adoption bug fix, pipeline integration, frontend sync | M1, M2, M3 | DONE |
| 5 | E2E Verification & Hardening | E2E tests + Tier 5 adversarial hardening | M4, E2E | DONE |
| 6 | 15-Shelter Regional Expansion & UX | 7 nearby/local scrapers, AARCS/CHS/FRFA/Calgary/Pawsitive fixes, coat color guard, concurrent pipeline, 6am CT schedule, Newest First + unseen UI | M5 | DONE |

## Interface Contracts
### Scraper Module Contract
Every scraper module must expose:
```python
def scrape_<shelter_key>_cats() -> list[dict]:
    """
    Returns list of dicts with exact 15 keys:
    - id: str (lowercase shelter_prefix + id)
    - name: str
    - shelter: str
    - shelter_location: str
    - shelter_phone: str
    - sex: str ('Female', 'Male', 'Unknown')
    - age_str: str
    - breed: str
    - personality: str
    - image_url: str
    - images: list[str]
    - photos_count: int (== len(images))
    - bio: str
    - adoption_url: str
    - source_type: str
    """
```
- Must use `requests.get(...)` directly (not `requests.Session().get`) with descriptive desktop User-Agent and timeout (12–20s).
- Must never raise an unhandled exception to caller; return `[]` or partial list on error.

