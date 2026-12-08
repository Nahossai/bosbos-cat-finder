import calendar
import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from urllib.parse import unquote, urljoin

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

HAPPYCAT_URL = "https://www.happycatsanctuary.net/adoptable-cats"
BASE_URL = "https://www.happycatsanctuary.net"

SHELTER_NAME = "Happy Cat Sanctuary Society of Alberta"
SHELTER_LOCATION = "Strathmore, AB (~35 min E of Calgary)"
SHELTER_PHONE = "(403) 983-2287"
SOURCE_TYPE = "Cat-Only Rescue"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Known shared site header/footer asset hashes on happycatsanctuary.net
SITE_ASSET_SLUGS = {
    "bebd84_26b7f6a48147464d87316b79e7311e54~mv2.jpg",
    "01c3aff52f2a4dffa526d7a9843d46ea.png",
    "0fdef751204647a3bbd7eaa2827ed4f9.png",
}

BOILERPLATE_LINES = {
    "home",
    "adoptable cats",
    "about us",
    "donate",
    "q&a cat care",
    "tnr and feral cat info",
    "more",
    "happycatsanctuary@gmail.com",
    "403-804-8571",
    "(403) 983-2287",
}

MONTH_NAME_MAP = {}
for idx in range(1, 13):
    MONTH_NAME_MAP[calendar.month_name[idx].lower()] = idx
    MONTH_NAME_MAP[calendar.month_abbr[idx].lower()] = idx
MONTH_NAME_MAP["sept"] = 9


def _clean_text(raw: str) -> str:
    """Cleans whitespace, zero-width spaces, and HTML entities."""
    if not raw:
        return ""
    cleaned = html.unescape(raw).replace("\u200b", "").replace("\ufeff", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_dob_or_age(raw_age: str, bio: str = "") -> str:
    """
    Converts Happy Cat age/birthdate strings (e.g. 'May 2026', 'May \'26', '01/26',
    '09/01/2025', 'Approx 1 year', '>1yr') into concrete duration strings for ranker.py.
    """
    s = _clean_text(raw_age)
    if not s:
        if re.search(r"\bkittens?\b", bio, re.I):
            return "12 weeks"
        return "Unknown"

    now_date = datetime.now(timezone.utc).date()
    dob = None

    # 1. MM/DD/YYYY
    m_mdy = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m_mdy:
        try:
            dob = date(int(m_mdy.group(3)), int(m_mdy.group(1)), int(m_mdy.group(2)))
        except ValueError:
            dob = None

    # 2. MM/YYYY or MM/YY (e.g. 03/2026 or 01/26)
    if dob is None:
        m_my_num = re.fullmatch(r"(\d{1,2})/(\d{2,4})", s)
        if m_my_num:
            mo = int(m_my_num.group(1))
            yr = int(m_my_num.group(2))
            if yr < 100:
                yr += 2000
            try:
                dob = date(yr, mo, 15)
            except ValueError:
                dob = None

    # 3. Month YYYY or Month 'YY (e.g. "May 2026", "May '26", "Aug 2019")
    if dob is None:
        m_my_word = re.fullmatch(r"([A-Za-z]+)\s+'?(\d{2,4})", s)
        if m_my_word:
            mo = MONTH_NAME_MAP.get(m_my_word.group(1).lower())
            yr = int(m_my_word.group(2))
            if yr < 100:
                yr += 2000
            if mo:
                try:
                    dob = date(yr, mo, 15)
                except ValueError:
                    dob = None

    if dob is not None:
        days = (now_date - dob).days
        if days >= -31:
            if days <= 0:
                days = 7
            weeks = days / 7.0
            if weeks <= 22.0:
                whole_weeks = max(1, round(weeks))
                return "1 week" if whole_weeks == 1 else f"{whole_weeks} weeks"
            if days < 365:
                months = max(5, round(days / 30.44))
                if months >= 12:
                    return "1 year"
                return "1 month" if months == 1 else f"{months} months"
            years = days // 365
            return "1 year" if years == 1 else f"{years} years"

    # 4. Explicit duration expressions ("Approx 1 year", "8-9 years", ">1yr", "Approx 9 months")
    m_wk = re.search(r"(\d+(?:\.\d+)?)\s*(?:weeks?|wks?)\b", s, re.I)
    if m_wk:
        val = m_wk.group(1)
        return f"{val} week" if val == "1" else f"{val} weeks"

    m_mo = re.search(r"(\d+(?:\.\d+)?)\s*(?:months?|mos?)\b", s, re.I)
    if m_mo:
        val = m_mo.group(1)
        return f"{val} month" if val == "1" else f"{val} months"

    m_yr = re.search(r"(\d+(?:\.\d+)?)\s*(?:-\s*\d+(?:\.\d+)?)?\s*(?:years?|yrs?)\b", s, re.I)
    if m_yr:
        val = m_yr.group(1)
        return f"{val} year" if val == "1" else f"{val} years"

    if "kitten" in s.lower():
        return "12 weeks"
    if "adult" in s.lower():
        return "2 years"
    if "senior" in s.lower():
        return "8 years"

    return "Unknown"


def _parse_breed_and_sex(breed_line: str, slug: str, raw_name: str, bio: str) -> tuple[str, str]:
    """Extracts clean breed/coat string and normalized sex ('Female', 'Male', 'Unknown')."""
    line = _clean_text(breed_line)
    sex = "Unknown"

    # 1. Explicit sex in breed/coat/sex line
    if re.search(r"\bfemale\b", line, re.I):
        sex = "Female"
    elif re.search(r"\bmale\b", line, re.I):
        sex = "Male"

    # Clean trailing/standalone sex word from breed field
    clean_breed = re.sub(r"[,;\-\s]*\b(female|male)\b", "", line, flags=re.I).strip(" ,;-")
    if not clean_breed:
        clean_breed = "Domestic Short Hair"

    # 2. Check slug suffix (-f / -m) or trailing F/M in raw H1 title
    if sex == "Unknown":
        unquoted_slug = unquote(slug).lower()
        if unquoted_slug.endswith("-f") or re.search(r"\bF\b", raw_name):
            sex = "Female"
        elif unquoted_slug.endswith("-m") or re.search(r"\bM\b", raw_name):
            sex = "Male"

    # 3. Check bio/name gender hints and pronouns
    if sex == "Unknown":
        combined_low = f"{raw_name} {bio}".lower()
        # Check strong pronoun counts
        she_score = len(re.findall(r"\b(she|her|hers|gal|girl|mom|momma|queen)\b", combined_low))
        he_score = len(re.findall(r"\b(he|him|his|boy|guy)\b", combined_low))
        if she_score > he_score and she_score >= 1:
            sex = "Female"
        elif he_score > she_score and he_score >= 1:
            sex = "Male"

    return clean_breed, sex


def _is_valid_cat_wix_slug(slug_file: str) -> bool:
    """Filters out common site logos, social icons, and non-cat assets."""
    low = slug_file.lower()
    if low in SITE_ASSET_SLUGS:
        return False
    if any(kw in low for kw in ("logo", "instagram", "facebook", "twitter", "tiktok", "youtube", "icon", "favicon", ".svg")):
        return False
    return True


def _extract_cat_images(soup: BeautifulSoup) -> list[str]:
    """Extracts cat gallery images from <main> (excluding site header/footer logos and icons)."""
    photos = []
    container = soup.find("main") or soup

    candidates = []
    for img in container.find_all("img"):
        src = img.get("src") or img.get("data-src") or ""
        if src:
            candidates.append(src)

    for match in re.finditer(
        r"https?://static\.wixstatic\.com/media/([a-zA-Z0-9_~.-]+\.(?:jpg|jpeg|png|webp|gif|heic))",
        str(container),
        re.I,
    ):
        candidates.append(match.group(0))

    if not candidates:
        og_img = soup.find("meta", property="og:image")
        if og_img and og_img.get("content"):
            candidates.append(og_img["content"])

    for raw in candidates:
        m = re.search(
            r"static\.wixstatic\.com/media/([a-zA-Z0-9_~.-]+\.(?:jpg|jpeg|png|webp|gif|heic))",
            raw,
            re.I,
        )
        if not m:
            continue
        media_file = m.group(1)
        if not _is_valid_cat_wix_slug(media_file):
            continue
        canonical = f"https://static.wixstatic.com/media/{media_file}"
        if canonical not in photos:
            photos.append(canonical)

    return photos


def _fetch_happycat_profile(profile_url: str) -> dict | None:
    """Fetches and parses an individual Happy Cat Sanctuary profile page."""
    raw_slug = profile_url.rstrip("/").split("/adoptable-cats/")[-1]
    clean_slug = re.sub(r"[^a-z0-9]+", "_", unquote(raw_slug).lower()).strip("_")
    if not clean_slug:
        return None
    cat_id = f"happycat_{clean_slug}"

    try:
        resp = None
        for attempt in range(2):
            try:
                resp = requests.get(profile_url, headers=HEADERS, timeout=15)
                break
            except requests.exceptions.RequestException:
                if attempt == 1:
                    raise
        if resp is None or resp.status_code != 200:
            logger.warning(
                f"Happy Cat profile {profile_url} returned HTTP {getattr(resp, 'status_code', 'None')}"
            )
            return None

        soup = BeautifulSoup(resp.text, "html.parser")
        main = soup.find("main") or soup

        h1 = main.find("h1") or soup.find("h1")
        raw_name = _clean_text(h1.get_text(" ", strip=True)) if h1 else unquote(raw_slug).replace("-", " ").title()
        if not raw_name:
            raw_name = unquote(raw_slug).replace("-", " ").title()

        if re.search(r"\badopted\b", raw_name, re.I):
            return None

        personality = "Available for Adoption"
        if re.search(r"\bpending\b", raw_name, re.I):
            personality = "Adoption Pending"

        display_name = re.sub(r"\s*\bPENDING\b", "", raw_name, flags=re.I).strip()

        # Collect content <p> paragraphs inside <main> preserving blank placeholder slots (\u200b)
        content_ps = []
        for p in main.find_all("p"):
            raw_p = p.get_text(" ", strip=True)
            cleaned_p = _clean_text(raw_p)
            low_p = cleaned_p.lower()
            if low_p in BOILERPLATE_LINES or low_p.startswith("©"):
                continue
            # Keep zero-width placeholder if it's the empty age slot, ignore completely empty tags without text
            if not raw_p and not cleaned_p:
                continue
            content_ps.append(cleaned_p)

        # Identify breed/coat/sex line, age line, and bio
        breed_idx = None
        for idx, txt in enumerate(content_ps[:4]):
            if re.search(
                r"\b(dsh|dmh|dlh|domestic|short\s*hair|long\s*hair|medium\s*hair|tabby|calico|torbie|tuxedo)\b",
                txt,
                re.I,
            ):
                breed_idx = idx
                break

        age_raw = ""
        breed_line = ""
        bio_parts = []

        if breed_idx is not None:
            breed_line = content_ps[breed_idx]
            if breed_idx > 0:
                age_raw = content_ps[0]
            bio_parts = content_ps[breed_idx + 1:]
        else:
            if len(content_ps) >= 3:
                age_raw, breed_line = content_ps[0], content_ps[1]
                bio_parts = content_ps[2:]
            elif len(content_ps) == 2:
                age_raw, bio_parts = content_ps[0], [content_ps[1]]
            elif len(content_ps) == 1:
                bio_parts = [content_ps[0]]

        bio = " ".join(p for p in bio_parts if p).strip()
        if not bio:
            bio = f"{display_name} is available for adoption at {SHELTER_NAME}."

        age_str = _parse_dob_or_age(age_raw, bio)
        breed, sex = _parse_breed_and_sex(breed_line, raw_slug, raw_name, bio)
        images = _extract_cat_images(soup)

        return {
            "id": cat_id,
            "name": display_name,
            "shelter": SHELTER_NAME,
            "shelter_location": SHELTER_LOCATION,
            "shelter_phone": SHELTER_PHONE,
            "sex": sex,
            "age_str": age_str,
            "breed": breed,
            "personality": personality,
            "image_url": images[0] if images else "",
            "images": images,
            "photos_count": len(images),
            "bio": bio,
            "adoption_url": profile_url,
            "source_type": SOURCE_TYPE,
        }

    except Exception as e:
        logger.warning(f"Error fetching Happy Cat profile {profile_url}: {e}")
        return None


def scrape_happycat_cats() -> list[dict]:
    """
    Scrapes adoptable cats from Happy Cat Sanctuary Society of Alberta.
    Discovers all /adoptable-cats/<slug> profile URLs and concurrently fetches each profile.
    Returns a list of standardized cat dictionaries adhering to PROJECT.md.
    """
    cats = []
    profile_urls = []
    seen_urls = set()

    try:
        resp = requests.get(HAPPYCAT_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if "/adoptable-cats/" not in href:
                continue
            full_url = urljoin(BASE_URL, href).split("#")[0].split("?")[0].rstrip("/")
            slug_part = full_url.split("/adoptable-cats/")[-1]
            if not slug_part or full_url == HAPPYCAT_URL:
                continue
            if full_url not in seen_urls:
                seen_urls.add(full_url)
                profile_urls.append(full_url)

        if profile_urls:
            with ThreadPoolExecutor(max_workers=4) as executor:
                results = list(executor.map(_fetch_happycat_profile, profile_urls))
            seen_ids = set()
            for cat in results:
                if cat and cat["id"] not in seen_ids:
                    seen_ids.add(cat["id"])
                    cats.append(cat)

    except Exception as e:
        logger.error(f"Error scraping Happy Cat Sanctuary Society of Alberta: {e}")

    return cats
