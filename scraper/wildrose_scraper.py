import html
import json
import logging
import re
from datetime import date, datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

WILDROSE_URL = "https://www.wildrosehumane.ca/adoptable-animals"
BASE_URL = "https://www.wildrosehumane.ca"
SHELTER_NAME = "Wild Rose Humane Society"
SHELTER_LOCATION = "Didsbury, AB (~45 min N of Calgary)"
SHELTER_PHONE = "(403) 335-8297"
SOURCE_TYPE = "Humane Society"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}

_BREED_EXPANSIONS = {
    "dsh": "Domestic Shorthair",
    "dmh": "Domestic Mediumhair",
    "dlh": "Domestic Longhair",
}


def _clean_wix_image_url(val) -> str:
    """
    Normalizes Wix image descriptors or URLs to a static wixstatic CDN URL:
    e.g. 'wix:image://v1/cf873a_abc~mv2.jpg/Name.jpg#originWidth=...'
    -> 'https://static.wixstatic.com/media/cf873a_abc~mv2.jpg'
    """
    if not val:
        return ""
    if isinstance(val, dict):
        if val.get("type") and str(val.get("type")).lower() != "image":
            return ""
        val = val.get("slug") or val.get("src") or ""
    if not isinstance(val, str):
        return ""
    val = val.strip()
    if not val:
        return ""
    if val.startswith("http://") or val.startswith("https://"):
        return val
    m = re.search(r"wix:image://v1/([^/#]+)", val)
    if m:
        return f"https://static.wixstatic.com/media/{m.group(1)}"
    if "~mv2" in val or val.lower().endswith(
        (".jpg", ".jpeg", ".png", ".webp", ".gif", ".jfif")
    ):
        return f"https://static.wixstatic.com/media/{val}"
    return ""


def _compute_age_from_birthday(birthday_val, today_utc: date | None = None) -> str:
    """
    Computes a parseable age string in weeks (if <= 22 weeks) or months/years
    from an ISO birthday ('YYYY-MM-DD' or Wix $date dict) relative to UTC today.
    """
    if not birthday_val:
        return "Unknown"
    if isinstance(birthday_val, dict):
        birthday_val = birthday_val.get("$date") or ""
    if not isinstance(birthday_val, str):
        return "Unknown"

    bday_str = birthday_val.strip()[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", bday_str):
        return "Unknown"

    try:
        bday = date.fromisoformat(bday_str)
    except ValueError:
        return "Unknown"

    if today_utc is None:
        today_utc = datetime.now(timezone.utc).date()

    days = (today_utc - bday).days
    if days < 0:
        return "Unknown"

    weeks = max(1, round(days / 7.0)) if days > 0 else 1
    if weeks <= 22:
        return f"{weeks} week{'s' if weeks != 1 else ''}"

    months = max(1, round(days / 30.4375))
    if months < 12:
        return f"{months} month{'s' if months != 1 else ''}"

    years = days // 365
    rem_months = round((days % 365) / 30.4375)
    if rem_months >= 12:
        years += 1
        rem_months = 0
    if years <= 0:
        years = 1
        rem_months = 0

    if rem_months > 0:
        return (
            f"{years} year{'s' if years != 1 else ''}, "
            f"{rem_months} month{'s' if rem_months != 1 else ''}"
        )
    return f"{years} year{'s' if years != 1 else ''}"


def _normalize_sex(raw_sex) -> str:
    if not raw_sex:
        return "Unknown"
    low = str(raw_sex).strip().lower()
    if "female" in low or low == "f":
        return "Female"
    if "male" in low or low == "m":
        return "Male"
    return "Unknown"


def _normalize_breed(raw_breed) -> str:
    if not raw_breed:
        return "Domestic Shorthair"
    cleaned = html.unescape(str(raw_breed)).strip()
    if not cleaned:
        return "Domestic Shorthair"
    return _BREED_EXPANSIONS.get(cleaned.lower(), cleaned)


def _strip_html(raw_html) -> str:
    if not raw_html:
        return ""
    text = BeautifulSoup(str(raw_html), "html.parser").get_text(separator=" ", strip=True)
    text = html.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def scrape_wildrose_cats() -> list[dict]:
    """
    Scrapes adoptable cats from Wild Rose Humane Society (Wix CMS).
    Extracts records from <script id="wix-warmup-data"> ->
    appsWarmupData.dataBinding.dataStore.recordsByCollectionId.AdoptableAnimals.
    Returns a list of standardized cat dictionaries adhering to the PROJECT.md contract.
    """
    cats: list[dict] = []
    seen_ids: set[str] = set()

    try:
        resp = requests.get(WILDROSE_URL, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        warmup_script = soup.find("script", id="wix-warmup-data")
        if not warmup_script or not warmup_script.string:
            logger.error("Could not find <script id='wix-warmup-data'> on Wild Rose Humane Society page.")
            return []

        data = json.loads(warmup_script.string)
        if not isinstance(data, dict):
            return []

        records = (
            data.get("appsWarmupData", {})
            .get("dataBinding", {})
            .get("dataStore", {})
            .get("recordsByCollectionId", {})
            .get("AdoptableAnimals", {})
        )
        if not isinstance(records, dict):
            logger.warning("Wild Rose AdoptableAnimals collection missing or invalid.")
            return []

        today_utc = datetime.now(timezone.utc).date()

        for record_key, record in records.items():
            if not isinstance(record, dict):
                continue

            species = str(record.get("species") or "").strip().lower()
            if "cat" not in species:
                continue

            status_raw = str(record.get("animalStatus") or "").strip()
            status_lower = status_raw.lower()
            name = html.unescape(str(record.get("title") or "Unknown")).strip() or "Unknown"

            if "adopted" in status_lower or "been adopted" in name.lower():
                continue

            personality = (
                "Adoption Pending"
                if "pending" in status_lower
                else "Available for Adoption"
            )

            sex = _normalize_sex(record.get("sex"))
            age_str = _compute_age_from_birthday(record.get("birthday"), today_utc=today_utc)
            breed = _normalize_breed(record.get("breed"))

            # Images: mainImage + additionalImages
            images: list[str] = []
            main_img = _clean_wix_image_url(record.get("mainImage"))
            if main_img:
                images.append(main_img)

            add_imgs = record.get("additionalImages") or []
            if isinstance(add_imgs, list):
                for item in add_imgs:
                    img_url = _clean_wix_image_url(item)
                    if img_url and img_url not in images:
                        images.append(img_url)

            # Bio
            bio = _strip_html(record.get("bio"))
            if not bio:
                bio = (
                    f"{name} is a {sex.lower()} {breed} ({age_str}) looking for "
                    f"a loving home with {SHELTER_NAME}."
                )

            # Adoption URL & clean ID
            link = str(record.get("link-adoptable-animals-1-title") or "").strip()
            if link.startswith("http://") or link.startswith("https://"):
                adoption_url = link
            elif link:
                adoption_url = urljoin(BASE_URL, link)
            else:
                adoption_url = WILDROSE_URL

            raw_id = str(record.get("_id") or record_key or "").strip()
            slug_part = link.rstrip("/").split("/")[-1] if link else raw_id
            clean_slug = re.sub(r"[^a-z0-9_-]+", "_", slug_part.lower()).strip("_")
            if not clean_slug:
                clean_slug = re.sub(r"[^a-z0-9_-]+", "_", raw_id.lower()).strip("_") or "cat"

            cat_id = f"wildrose_{clean_slug}"
            if cat_id in seen_ids:
                fallback_id = re.sub(r"[^a-z0-9_-]+", "_", raw_id.lower()).strip("_")
                if fallback_id and f"wildrose_{fallback_id}" not in seen_ids:
                    cat_id = f"wildrose_{fallback_id}"
                else:
                    continue
            seen_ids.add(cat_id)

            cats.append(
                {
                    "id": cat_id,
                    "name": name,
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
                    "adoption_url": adoption_url,
                    "source_type": SOURCE_TYPE,
                }
            )

    except Exception as e:
        logger.error(f"Error scraping {SHELTER_NAME}: {e}")

    return cats
