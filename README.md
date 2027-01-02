# 🐾 Bosbos Cat Finder

> 🎉 **Status: Retired (January 2027) — Search Complete!**
> Automated daily GitHub Actions scraping and external cloud polling have been disabled now that the search is over. All source code, tests, shelter guides, and the final kitten shortlist snapshot remain preserved as a static archive on [GitHub Pages](https://nahossai.github.io/bosbos-cat-finder/).

> Automated daily scraper & interactive dashboard designed to find **Bosbos** — a female kitten ($\le 20\text{ weeks}$, the younger the better) with bright/white colors and cute features across **15 Calgary and surrounding Alberta adoption centers and rescues**.

---

## 🌟 Key Features

1. **Concurrent 15-Shelter Regional Scraper (`scrape_and_update.py`)**:
   - Scrapes **9 Calgary rescues** and **6 nearby regional shelters** (Cochrane, Crossfield/Airdrie, High River, Strathmore, Didsbury, Canmore) concurrently via `ThreadPoolExecutor(max_workers=6)` with per-shelter fault isolation.
   - Tracks persistent `first_seen` timestamps, `is_new_today` flags, and per-shelter adoption transitions in SQLite (`data/bosbos.db`).
2. **Bosbos Intelligence & Ranking Engine (`scraper/ranker.py`)**:
   - **Strict Filtering**: Female ONLY, $\le 20.5\text{ weeks}$ (kittens).
   - **Youth Weighting (40 pts)**: Prioritizes younger kittens ($\le 9\text{ wks} > 12\text{ wks} > 15\text{ wks} > 18\text{ wks} > 20.5\text{ wks}$).
   - **Bright/White Palette Scoring (40 pts)**: True bright white, cream, flame point, lynx point, lilac point, ivory, peach, buff, champagne (`40` pts); pastel calico, light mix, and dark/tabby coats with minor white markings (`30` pts); standard coats (`10` pts).
   - **Cute Personality & Facial Analysis (20 pts)**: Identifies affectionate traits like cuddle, sweet, tiny, purr, big eyes, playful, snuggle.
3. **Newest-First Discovery & Friend Voting Dashboard (`public/`)**:
   - **Default Newest First Sorting**: Shortlist opens sorted by **Newest First** (`first_seen` descending) so newly listed kittens appear immediately at the top, alongside **Bosbos Match Score**, **Youngest First**, and **Most Liked by Friends**.
   - **New Since Last Visit & Freshness Tracking**:
     - **"New Since Last Visit" Banner** (`localStorage`-backed unseen tracking) with 1-click **Show Only Unseen** and **Mark All Seen** controls.
     - **`NEW` (≤24h)**, **`UNSEEN`**, and **`⏳ Pending`** card badges plus `"Added X ago • MMM D"` freshness timestamps.
     - Quick filter tabs for **All Matches**, **New 24h**, **This Week**, **Unseen**, **Bright White / Cream**, **My Favorites**, and **Liked by Friends**.
     - Detail modal featuring a 3-bar **Bosbos Score Breakdown** (`Youth`, `Coat`, `Temperament`) and Central Time `First Spotted` / `Last Verified` timestamps.
   - **Friend Voting & 15-Shelter Guide**: Shareable `?picks=...&by=...` voting links, toast notifications, cloud/Firebase sync, and a dedicated **Shelters & Fees (15)** guide (`public/shelters.html`) with region filters and 1st-month cost breakdowns.
4. **Automated Daily 6:00 AM CT Runner**:
   - GitHub Actions workflow runs every morning at **6:00 AM Central Time (12:00 UTC CST)** (`cron: '0 12 * * *'`).
   - Automatically commits fresh candidates and deploys to GitHub Pages and Firebase Hosting.

---

## 🚀 Quick Start (Local Run)

```bash
# 1. Clone repository
git clone https://github.com/Nahossai/bosbos-cat-finder.git
cd bosbos-cat-finder

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run 15-shelter scraper pipeline
python3 scrape_and_update.py

# 4. Preview local dashboard
cd public && python3 -m http.server 8080
# Open http://localhost:8080 in your browser
```

---

## 🔥 Deploying to Firebase Hosting

### Step 1: Set your Firebase Project ID
Open `.firebaserc` and replace `YOUR_FIREBASE_PROJECT_ID` with your Firebase project ID:
```json
{
  "projects": {
    "default": "your-firebase-project-id"
  }
}
```

### Step 2: (Optional) Connect Firebase Realtime Database for Live Friend Syncing
Open `public/firebase-config.js` and paste your Firebase Web App credentials:
```javascript
window.FIREBASE_CONFIG = {
  apiKey: "AIzaSy...",
  authDomain: "your-project.firebaseapp.com",
  databaseURL: "https://your-project-default-rtdb.firebaseio.com",
  projectId: "your-project-id",
  storageBucket: "your-project.appspot.com",
  appId: "1:..."
};
```
*(If left empty, friend likes sync via the built-in cloud endpoint and local browser storage.)*

### Step 3: Deploy via CLI
```bash
npm install -g firebase-tools
firebase login
firebase deploy --only hosting
```

### Step 4: Enable Automated Deployments via GitHub Actions
To let GitHub Actions deploy to Firebase automatically every day:
1. Generate a Firebase service account key in the Firebase Console (`Project Settings -> Service Accounts -> Generate new private key`).
2. In your GitHub repository, navigate to **Settings -> Secrets and variables -> Actions**.
3. Add two secrets:
   - `FIREBASE_SERVICE_ACCOUNT`: The JSON content of your service account key.
   - `FIREBASE_PROJECT_ID`: Your Firebase project ID.
4. The workflow will automatically scrape and deploy every morning at **6:00 AM Central Time (12:00 UTC CST)**!

---

## 🏛️ 15 Calgary & Nearby Cat Shelters Directory

### Calgary Metro Shelters (9)

| Organization | Location | Kitten Fee | Website & Focus |
| :--- | :--- | :--- | :--- |
| **MEOW Foundation** | Calgary NE (35 Skyline Cres NE) & Kensington Café | **$225** | [meowfoundation.com](https://meowfoundation.com/adoptable-cats/) — Cat-only rescue, Regal Cat Café partner, 4-wk trial insurance. |
| **Calgary Humane Society** | Calgary SE (4455 110 Ave SE) | **$245 – $295** | [calgaryhumane.ca](https://www.calgaryhumane.ca/adopt/cats/) — Open-admission shelter with same-day walk-in adoption. |
| **City of Calgary Animal Services** | Calgary SE (2201 Portland St SE) | **$169 + GST** | [calgary.ca/pets](https://www.calgary.ca/pets/adoption.html) — Municipal shelter on 24PetConnect; includes free 6-mo City Licence. |
| **AARCS (Alberta Animal Rescue Crew)** | Calgary SE (5060 74 Ave SE) & Fosters | **$250** | [aarcs.ca](https://aarcs.ca/adoptable-cats/) — Safe Haven facility + in-home foster personality reports. |
| **Pawsitive Match Rescue Foundation** | Calgary Foster Network | **$230 – $260** | [pawsitivematch.org](https://www.pawsitivematch.org/) — Grassroots foster-based rescue across Calgary. |
| **Animal Rescue Foundation (ARF) Alberta** | Calgary Foster Network | **$225 – $250** | [arf.ab.ca](https://arf.ab.ca/adopt/adopt-a-cat/) — Foster homes & Calgary pet retail partners. |
| **Feline Rescue Foundation of Alberta (FRFA)** | Calgary Foster Network | **$150 – $200** | [frfa.ca](https://frfa.ca/adopt-a-cat/) — Dedicated cat specialist rescue since 1995. |
| **Furball Force Animal Rescue** | Calgary Foster Network & Pet Valu Partners | **$225** | [furballforce.org](https://www.furballforce.org/adoptable-cats) — Foster-based rescue; kittens <6 mo paired with sibling or resident cat. |
| **Calgary Animal Rescue Society (CARS)** | Calgary Foster Network | **$175** | [calgaryanimalrescue.com](https://calgaryanimalrescue.com/adoptable-kittens/) — Foster-based rescue with 1–3 FVRCP shots & spay/neuter included. |

### Nearby Regional Shelters (6)

| Organization | Location & Drive Time | Kitten Fee | Website & Focus |
| :--- | :--- | :--- | :--- |
| **Cochrane & Area Humane Society** | Cochrane, AB (**~15–20 min W** of Calgary) | **$225** | [cochranehumane.ca](https://www.cochranehumane.ca/adopt) — High kitten & litter intake, 4-wk trial insurance. |
| **Tails to Tell Animal Rescue Shelter** | Crossfield, AB (**~25 min N** of Calgary) | **$175 – $225** | [tailstotell.ca](https://tailstotell.ca/) — No-cull cat-only shelter serving Crossfield, Airdrie & Calgary. |
| **Heaven Can Wait Animal Rescue** | High River / Foothills, AB (**~35 min S** of Calgary) | **$175 – $225** | [heavencanwait.ca](https://www.heavencanwait.ca/pets-for-adoption) — Foothills sanctuary (online application required before visiting). |
| **Happy Cat Sanctuary Society** | Strathmore, AB (**~35 min E** of Calgary) | **$175 – $200** | [happycatsanctuary.net](https://www.happycatsanctuary.net/adoptable-cats) — No-kill cat-only charity including rabies & microchip. |
| **Wild Rose Humane Society** | Didsbury, AB (**~45 min N** of Calgary) | **$200 flat** | [wildrosehumane.ca](https://www.wildrosehumane.ca/adoptable-animals) — Includes 1st & 2nd HCP + FeLV shots and 6-wk PetSecure insurance. |
| **Bow Valley SPCA** | Canmore, AB (**~55 min W** of Calgary) | **$175 – $225** | [bowvalleyspca.org](https://www.bowvalleyspca.org/adopt/cats/) — No-kill SPCA with FIV/FeLV SNAP testing and rabies vaccination. |

See [public/shelters.html](public/shelters.html) for full veterinary inclusions, driving notes, and 1st-month cost breakdowns.

---

## 🧪 Testing

```bash
python3 -m unittest discover tests
```

