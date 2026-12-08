import calendar
import html
import json
import logging
import re
from datetime import date, datetime, timezone

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

FURBALL_URL = "https://www.furballforce.org/adoptable-cats"
BASE_URL = "https://www.furballforce.org"
SHELTER_NAME = "Furball Force Animal Rescue"
SHELTER_LOCATION = "Calgary, AB"
SHELTER_PHONE = "info@furballforce.org"
SOURCE_TYPE = "Foster-Based Rescue"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

MONTH_NAME_MAP = {}
for idx in range(1, 13):
    MONTH_NAME_MAP[calendar.month_name[idx].lower()] = idx
    MONTH_NAME_MAP[calendar.month_abbr[idx].lower()] = idx
MONTH_NAME_MAP["sept"] = 9


def _clean_wix_image_url(val: str) -> str:
    """Normalizes Wix image references to canonical static.wixstatic.com CDN URLs."""
    if not val or not isinstance(val, str):
        return ""
    val = val.strip()
    m = re.search(r"wix:image://v1/([^/#?]+)", val)
    if m:
        return f"https://static.wixstatic.com/media/{m.group(1)}"
    m_http = re.search(r"https?://static\.wixstatic\.com/media/([^/#?]+)", val)
    if m_http:
        return f"https://static.wixstatic.com/media/{m_http.group(1)}"
    if val.startswith("http"):
        return val
    if "~mv2" in val or val.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
        return f"https://static.wixstatic.com/media/{val.lstrip('/')}"
    return ""


def _clean_description(raw_desc: str) -> str:
    """Strips any HTML tags and normalizes whitespace in cat descriptions."""
    if not raw_desc:
        return ""
    if "<" in raw_desc and ">" in raw_desc:
        text = BeautifulSoup(raw_desc, "html.parser").get_text(separator=" ", strip=True)
    else:
        text = raw_desc
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_dob_date(text: str) -> date | None:
    """Parses DOB strings like MM/DD/YYYY, YYYY-MM-DD, Month D, YYYY, or Month YYYY."""
    if not text:
        return None
    s = text.strip()

    # YYYY-MM-DD
    m_iso = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", s)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            pass

    # MM/DD/YYYY or M/D/YYYY
    m_mdy = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", s)
    if m_mdy:
        try:
            return date(int(m_mdy.group(3)), int(m_mdy.group(1)), int(m_mdy.group(2)))
        except ValueError:
            pass

    # Month D, YYYY (e.g. March 16, 2026)
    m_mdy_word = re.search(r"\b([A-Za-z]+)\s+(\d{1,2}),?\s+(\d{4})\b", s)
    if m_mdy_word:
        month = MONTH_NAME_MAP.get(m_mdy_word.group(1).lower())
        if month:
            try:
                return date(int(m_mdy_word.group(3)), month, int(m_mdy_word.group(2)))
            except ValueError:
                pass

    # Month YYYY (e.g. August 2026) -> midpoint day 15
    m_my = re.search(r"\b([A-Za-z]+)\s+(\d{4})\b", s)
    if m_my:
        month = MONTH_NAME_MAP.get(m_my.group(1).lower())
        if month:
            try:
                return date(int(m_my.group(2)), month, 15)
            except ValueError:
                pass

    # MM/YYYY
    m_num_my = re.search(r"\b(\d{1,2})/(\d{4})\b", s)
    if m_num_my:
        try:
            return date(int(m_num_my.group(2)), int(m_num_my.group(1)), 15)
        except ValueError:
            pass

    return None


def _compute_age_str(rec: dict, description: str) -> str:
    """Computes a parseable age string from rec['text'], bio DOB, or rec['age'] fallback."""
    now_date = datetime.now(timezone.utc).date()

    dob_candidates = [str(rec.get("text") or "").strip()]
    dob_bio_match = re.search(
        r"(?:estimated\s+(?:date\s+of\s+birth|dob)|dob|born)\s*:?\s*([^\n\r]+)",
        description,
        re.IGNORECASE,
    )
    if dob_bio_match:
        dob_candidates.append(dob_bio_match.group(1).strip())

    for candidate in dob_candidates:
        dob = _parse_dob_date(candidate)
        if not dob:
            continue
        days = (now_date - dob).days
        if days < -31:
            continue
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

    # Fallback to rec.get("age") category
    age_val = rec.get("age")
    age_tokens = []
    if isinstance(age_val, list):
        age_tokens = [str(x).strip().lower() for x in age_val if x]
    elif isinstance(age_val, str) and age_val.strip():
        age_tokens = [age_val.strip().lower()]

    joined_age = " ".join(age_tokens)
    if "kitten" in joined_age:
        return "12 weeks"
    if "young" in joined_age:
        return "8 months"
    if "senior" in joined_age:
        return "8 years"
    if "adult" in joined_age:
        return "2 years"

    return "Unknown"


def _parse_sex(rec: dict, description: str) -> str:
    """Parses normalized sex from rec['sex'], rec['sex1'], or description pronouns."""
    sex_val = rec.get("sex")
    sex_items = sex_val if isinstance(sex_val, list) else ([sex_val] if sex_val else [])
    sex_text = " ".join(str(x).strip().lower() for x in sex_items if x)
    if re.search(r"\bfemale\b", sex_text):
        return "Female"
    if re.search(r"\bmale\b", sex_text):
        return "Male"

    sex1 = str(rec.get("sex1") or "").strip()
    if "♀" in sex1 or re.search(r"\bfemale\b", sex1, re.I):
        return "Female"
    if "♂" in sex1 or re.search(r"\bmale\b", sex1, re.I):
        return "Male"

    desc_lower = (description or "").lower()
    if re.search(r"\b(female|spayed|girl|lady|queen)\b", desc_lower) and not re.search(
        r"\b(male|neutered|boy)\b", desc_lower
    ):
        return "Female"
    if re.search(r"\b(male|neutered|boy)\b", desc_lower) and not re.search(
        r"\b(female|spayed|girl|lady|queen)\b", desc_lower
    ):
        return "Male"

    she_count = len(re.findall(r"\b(she|her|hers)\b", desc_lower))
    he_count = len(re.findall(r"\b(he|him|his)\b", desc_lower))
    if she_count > he_count and she_count >= 1:
        return "Female"
    if he_count > she_count and he_count >= 1:
        return "Male"

    return "Unknown"


def _extract_images(rec: dict) -> list[str]:
    """Extracts unique Wix CDN image URLs from mediagallery and image fields."""
    photos = []
    gallery = rec.get("mediagallery") or []
    if isinstance(gallery, list):
        for item in gallery:
            if isinstance(item, dict):
                candidate = item.get("slug") or item.get("src") or item.get("url") or ""
            elif isinstance(item, str):
                candidate = item
            else:
                continue
            url = _clean_wix_image_url(candidate)
            if url and url not in photos:
                photos.append(url)

    for key, val in rec.items():
        if key == "mediagallery":
            continue
        if isinstance(val, str) and ("wix:image://" in val or "wixstatic.com/media/" in val):
            url = _clean_wix_image_url(val)
            if url and url not in photos:
                photos.append(url)

    return photos


def _is_adopted_or_unpublished(rec: dict, title: str, description: str) -> bool:
    """Checks if a Furball Force record is unpublished or already adopted."""
    pub_status = str(rec.get("_publishStatus") or "").strip().upper()
    if pub_status and pub_status != "PUBLISHED":
        return True
    if rec.get("adopted") is True:
        return True
    if re.search(r"(?:^|\s|[-–\[])adopted\b", title, re.IGNORECASE):
        return True
    if re.search(r"\b(has been adopted|i've been adopted|we've been adopted|no longer available)\b", description, re.IGNORECASE):
        return True
    return False


def scrape_furball_cats() -> list[dict]:
    """
    Scrapes adoptable cats from Furball Force Animal Rescue (Wix CMS).
    Extracts structured JSON from <script id="wix-warmup-data"> -> AdoptableCats.
    Returns a list of standardized cat dictionaries adhering to PROJECT.md.
    """
    cats = []
    seen_ids = set()

    try:
        resp = requests.get(FURBALL_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "html.parser")
        warmup_script = soup.find("script", id="wix-warmup-data")
        if not warmup_script or not warmup_script.string:
            logger.warning("Could not find <script id='wix-warmup-data'> on Furball Force page.")
            return []

        data = json.loads(warmup_script.string)
        records = (
            data.get("appsWarmupData", {})
            .get("dataBinding", {})
            .get("dataStore", {})
            .get("recordsByCollectionId", {})
            .get("AdoptableCats", {})
        )
        if not isinstance(records, dict):
            return []

        for record_key, rec in records.items():
            if not isinstance(rec, dict):
                continue

            raw_id = str(rec.get("_id") or record_key or "").strip()
            if not raw_id:
                continue

            cat_id = f"furball_{raw_id.lower().replace('-', '_')}"
            if cat_id in seen_ids:
                continue

            name = str(rec.get("title") or "Unknown").strip()
            raw_desc = str(rec.get("description") or "")
            bio = _clean_description(raw_desc)

            if _is_adopted_or_unpublished(rec, name, bio):
                continue

            seen_ids.add(cat_id)

            sex = _parse_sex(rec, raw_desc)
            age_str = _compute_age_str(rec, raw_desc)
            breed = str(rec.get("breed") or "").strip() or "Domestic Short Hair"
            images = _extract_images(rec)
            primary_image = images[0] if images else ""

            link = str(rec.get("link-adoptable-cats-title") or "").strip()
            if link.startswith("http"):
                adoption_url = link
            elif link:
                adoption_url = f"{BASE_URL}{link if link.startswith('/') else '/' + link}"
            else:
                adoption_url = FURBALL_URL

            personality = "Available for Adoption"
            if re.search(r"\b(adoption\s+pending|application\s+pending|pending)\b", name, re.I):
                personality = "Adoption Pending"

            if not bio:
                bio = f"{name} is a {sex.lower()} {breed} ({age_str}) looking for a loving home with {SHELTER_NAME}."

            cats.append({
                "id": cat_id,
                "name": name,
                "shelter": SHELTER_NAME,
                "shelter_location": SHELTER_LOCATION,
                "shelter_phone": SHELTER_PHONE,
                "sex": sex,
                "age_str": age_str,
                "breed": breed,
                "personality": personality,
                "image_url": primary_image,
                "images": images,
                "photos_count": len(images),
                "bio": bio,
                "adoption_url": adoption_url,
                "source_type": SOURCE_TYPE,
            })

    except Exception as e:
        logger.error(f"Error scraping Furball Force Animal Rescue: {e}")

    return cats
