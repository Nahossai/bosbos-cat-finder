import html
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

HCW_URL = "https://www.heavencanwait.ca/pets-for-adoption"
BASE_URL = "https://www.heavencanwait.ca"

SHELTER_NAME = "Heaven Can Wait Animal Rescue Foundation"
SHELTER_LOCATION = "High River / Foothills, AB (~35 min S of Calgary)"
SHELTER_PHONE = "(403) 601-2520"
SOURCE_TYPE = "Rescue Sanctuary"

CAT_CATEGORY_ID = "35327775-a0e4-77e1-1df6-e8d0dafc63f7"
DOG_CATEGORY_ID = "be83e0b1-c1d8-2c77-d9ff-3487b8e1a21e"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def _clean_text(raw_text: str) -> str:
    """Strips HTML tags and normalizes whitespace."""
    if not raw_text:
        return ""
    if "<" in raw_text and ">" in raw_text:
        text = BeautifulSoup(raw_text, "html.parser").get_text(separator=" ", strip=True)
    else:
        text = raw_text
    text = html.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _extract_catalog_products(html_text: str) -> tuple[list[dict], int]:
    """Extracts productsWithMetaData.list and totalCount from Wix warmup JSON."""
    soup = BeautifulSoup(html_text, "html.parser")
    warmup = soup.find("script", id="wix-warmup-data")
    if not warmup or not warmup.string:
        return [], 0

    data = json.loads(warmup.string)
    apps = data.get("appsWarmupData", {})
    if not isinstance(apps, dict):
        return [], 0

    for app_val in apps.values():
        if not isinstance(app_val, dict):
            continue
        for section_val in app_val.values():
            if not isinstance(section_val, dict):
                continue
            catalog = section_val.get("catalog")
            if isinstance(catalog, dict):
                category = catalog.get("category")
                if isinstance(category, dict):
                    pwmd = category.get("productsWithMetaData")
                    if isinstance(pwmd, dict) and isinstance(pwmd.get("list"), list):
                        plist = pwmd.get("list", [])
                        total = pwmd.get("totalCount")
                        total_count = int(total) if isinstance(total, int) else len(plist)
                        return plist, total_count
    return [], 0


def _extract_detail_product(html_text: str) -> dict | None:
    """Extracts the product dict from a Wix Stores product-page warmup JSON."""
    soup = BeautifulSoup(html_text, "html.parser")
    warmup = soup.find("script", id="wix-warmup-data")
    if not warmup or not warmup.string:
        return None
    try:
        data = json.loads(warmup.string)
    except Exception:
        return None

    apps = data.get("appsWarmupData", {})
    if not isinstance(apps, dict):
        return None

    for app_val in apps.values():
        if not isinstance(app_val, dict):
            continue
        for section_val in app_val.values():
            if not isinstance(section_val, dict):
                continue
            catalog = section_val.get("catalog")
            if isinstance(catalog, dict) and isinstance(catalog.get("product"), dict):
                return catalog["product"]
    return None


def _is_dog_record(name: str, bio: str, category_ids: list[str] | None = None) -> bool:
    """
    Determines whether a Heaven Can Wait product represents a dog rather than a cat.
    Uses Wix Stores categoryIds when present and falls back to compatibility-aware text analysis.
    """
    if category_ids:
        if DOG_CATEGORY_ID in category_ids and CAT_CATEGORY_ID not in category_ids:
            return True
        if CAT_CATEGORY_ID in category_ids:
            return False

    combined = f"{name} {bio}".lower()

    # Strip cat-compatibility phrasing about dogs (e.g. "cat-friendly dog", "fear of dogs")
    dog_masked = re.sub(
        r"\b(?:cat[- ]friendly\s+dogs?|fear\s+of\s+dogs?|objections?\s+to\s+dogs?|"
        r"tolerates?\s+dogs?|around\s+(?:other\s+)?dogs?|house\s+with\s+dogs?|"
        r"time\s+around\s+dogs?|work\s+with\s+dogs?|kind\s+of\s+dog|smaller\s+breed\s+dogs?)\b",
        " ",
        combined,
    )
    # Strip dog-compatibility phrasing about cats (e.g. "respectful to our cats", "ignores cats")
    cat_masked = re.sub(
        r"\b(?:our\s+cats?|home\s+with\s+cats?|work(?:s)?\s+with\s+cats?|"
        r"hard[- ]no\s+for\s+cats?|exposure\s+to\s+cats?|prey\s+drive\s+on\s+cats?|"
        r"(?:ignores?|chases?|tolerates?|around|good\s+with|fine\s+with|not\s+tested\s+with)\s+(?:our\s+)?cats?)\b",
        " ",
        combined,
    )

    has_cat_signal = bool(
        re.search(
            r"\b(cat|cats|kitten|kittens|feline|dsh|dmh|dlh|tabby|tortie|calico|"
            r"tuxedo|carry-cat|manx|purr|purrs|purring)\b",
            cat_masked,
        )
    )
    has_dog_signal = bool(
        re.search(
            r"\b(dog|dogs|puppy|puppies|pups|canine|mastiff|corgi|collie|heeler|"
            r"jack\s+russell|australian\s+shepherd|kangal|shepherd|husky|rottie|"
            r"pyrenees|pyr|lab\s*x|labrador|retriever|terrier|hound|poodle|beagle|"
            r"bark|housebreaking|leashwork|on\s+leash|crate\s*trained|cratework)\b",
            dog_masked,
        )
    )

    # Check weight >= 25 lbs (typical dog weight listing)
    weight_match = re.search(r"\b(\d{2,3})\s*lbs\b", combined)
    if weight_match and int(weight_match.group(1)) >= 25:
        has_dog_signal = True

    if has_dog_signal and not has_cat_signal:
        return True
    return False


def _infer_sex(name: str, bio: str) -> str:
    """Infers normalized sex from Heaven Can Wait name and bio text."""
    bio_low = (bio or "").lower()
    name_low = (name or "").lower()

    if re.search(r"\b(female|spayed|sisters)\b", bio_low) or re.search(r"\bmale\b", name_low):
        if re.search(r"\bmale\b", name_low) and not re.search(r"\bfemale\b", name_low):
            return "Male"
        if re.search(r"\b(female|spayed|sisters)\b", bio_low) and not re.search(r"\b(male|neutered)\b", bio_low):
            return "Female"
    if re.search(r"\b(male|neutered)\b", bio_low) and not re.search(r"\b(female|spayed)\b", bio_low):
        return "Male"

    she_count = len(re.findall(r"\b(she|her|hers|girl|mom|momma|queen)\b", bio_low))
    he_count = len(re.findall(r"\b(he|him|his|boy|fellow|guy)\b", bio_low))
    if she_count > he_count and she_count >= 1:
        return "Female"
    if he_count > she_count and he_count >= 1:
        return "Male"

    return "Unknown"


def _infer_age(bio: str, name: str = "") -> str:
    """Extracts a parseable age string from Heaven Can Wait descriptions."""
    text = f"{name} {bio}".strip()

    # Weeks (e.g. "9 weeks old", "12 - 14 weeks old")
    m_wk = re.search(r"(\d+(?:\.\d+)?)\s*(?:-\s*\d+(?:\.\d+)?\s*)?(?:weeks?|wks?)\b", text, re.I)
    if m_wk:
        val = m_wk.group(1)
        return f"{val} week" if val == "1" else f"{val} weeks"

    # Months (e.g. "4.5 mos", "5 months old")
    m_mo = re.search(r"(\d+(?:\.\d+)?)\s*(?:-\s*\d+(?:\.\d+)?\s*)?(?:months?|mos\.?)\b", text, re.I)
    if m_mo:
        val = m_mo.group(1)
        return f"{val} month" if val == "1" else f"{val} months"

    # Years (e.g. "2 - 3 years old", "1.5 years old", "in the 4 year old range")
    m_yr = re.search(r"(\d+(?:\.\d+)?)\s*(?:-\s*\d+(?:\.\d+)?\s*)?(?:years?|yrs?)\b", text, re.I)
    if m_yr:
        val = m_yr.group(1)
        return f"{val} year" if val == "1" else f"{val} years"

    if re.search(r"\bkittens?\b", text, re.I):
        return "12 weeks"

    if re.search(r"\b(?:litters?|no\s+more\s+than\s+\d+)\b", text, re.I):
        return "2 years"

    return "Unknown"


def _infer_breed(bio: str) -> str:
    """Infers coat/breed detail when explicitly stated in the bio."""
    low = (bio or "").lower()
    if "longhair" in low or "long hair" in low or "long-haired" in low:
        base = "Domestic Longhair"
    elif "medium hair" in low or "mediumhair" in low:
        base = "Domestic Medium Hair"
    else:
        base = "Domestic Shorthair"

    tags = []
    for kw, label in [
        (r"\btabby\b", "Tabby"),
        (r"\btorti(?:e|eshell)?\b", "Tortoiseshell"),
        (r"\bcalico\b", "Calico"),
        (r"\btuxedo\b", "Tuxedo"),
        (r"\bmanx\b", "Manx"),
    ]:
        if re.search(kw, low):
            tags.append(label)

    if tags:
        return f"{base} ({', '.join(tags)})"
    return base


def _collect_media_urls(media_list: list | None) -> list[str]:
    """Collects unique fullUrl image links from Wix Stores media arrays."""
    photos = []
    if not isinstance(media_list, list):
        return photos
    for item in media_list:
        if not isinstance(item, dict):
            continue
        url = str(item.get("fullUrl") or "").strip()
        if not url:
            raw = str(item.get("url") or "").strip()
            if raw.startswith("http"):
                url = raw
            elif raw:
                url = f"https://static.wixstatic.com/media/{raw.lstrip('/')}"
        if url and url.startswith("http") and url not in photos:
            photos.append(url)
    return photos


def _fetch_hcw_detail(prod: dict) -> dict | None:
    """Fetches a Heaven Can Wait product page, filters out dogs/adopted pets, and builds cat dict."""
    prod_id = str(prod.get("id") or "").strip()
    url_part = str(prod.get("urlPart") or "").strip()
    name = str(prod.get("name") or "Unknown").strip()
    ribbon = str(prod.get("ribbon") or "").strip()

    if not prod_id or not url_part:
        return None

    adoption_url = f"{BASE_URL}/product-page/{url_part}"
    bio = ""
    category_ids = list(prod.get("categoryIds") or [])
    photos = _collect_media_urls(prod.get("media"))

    try:
        resp = requests.get(adoption_url, headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            detail_prod = _extract_detail_product(resp.text)
            if detail_prod:
                if detail_prod.get("categoryIds"):
                    category_ids = list(detail_prod["categoryIds"])
                if detail_prod.get("description"):
                    bio = _clean_text(detail_prod["description"])
                detail_photos = _collect_media_urls(detail_prod.get("media"))
                for dp in detail_photos:
                    if dp not in photos:
                        photos.append(dp)
                if detail_prod.get("ribbon"):
                    ribbon = str(detail_prod["ribbon"]).strip()

            if not bio:
                og_desc = soup.find("meta", property="og:description")
                if og_desc and og_desc.get("content"):
                    bio = _clean_text(og_desc["content"])
    except Exception as e:
        logger.warning(f"Could not fetch Heaven Can Wait detail page for {name} ({url_part}): {e}")

    # Skip adopted animals
    if "ADOPTED" in ribbon.upper() or re.match(r"^adopted\b", bio, re.I) or "has been adopted" in bio.lower():
        return None

    # Filter out dogs
    if _is_dog_record(name, bio, category_ids):
        return None

    personality = "Available for Adoption"
    if "TRIAL" in ribbon.upper() or "PENDING" in ribbon.upper() or re.match(r"^in adoption trial\b", bio, re.I):
        personality = "Adoption Pending"
    elif "BONDED" in ribbon.upper() or "&" in name:
        personality = "Bonded Pair"

    sex = _infer_sex(name, bio)
    age_str = _infer_age(bio, name)
    breed = _infer_breed(bio)
    cat_id = f"hcw_{prod_id.lower().replace('-', '_')}"

    if not bio:
        bio = f"{name} is a {sex.lower()} {breed} available for adoption at {SHELTER_NAME}."

    return {
        "id": cat_id,
        "name": name,
        "shelter": SHELTER_NAME,
        "shelter_location": SHELTER_LOCATION,
        "shelter_phone": SHELTER_PHONE,
        "sex": sex,
        "age_str": age_str,
        "breed": breed,
        "personality": personality,
        "image_url": photos[0] if photos else "",
        "images": photos,
        "photos_count": len(photos),
        "bio": bio,
        "adoption_url": adoption_url,
        "source_type": SOURCE_TYPE,
    }


def scrape_heavencanwait_cats() -> list[dict]:
    """
    Scrapes adoptable cats from Heaven Can Wait Animal Rescue Foundation (Wix Stores).
    Handles Wix pagination, filters out dogs and adopted pets, and enriches via detail pages.
    Returns a list of standardized cat dictionaries adhering to PROJECT.md.
    """
    cats = []
    products_by_id = {}

    try:
        resp = requests.get(HCW_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()

        plist, total_count = _extract_catalog_products(resp.text)
        for p in plist:
            if isinstance(p, dict) and p.get("id"):
                products_by_id[p["id"]] = p

        # Fetch subsequent catalog pages when totalCount exceeds first page items
        page = 2
        while len(products_by_id) < total_count and page <= 10:
            try:
                p_resp = requests.get(f"{HCW_URL}?page={page}", headers=HEADERS, timeout=15)
                if p_resp.status_code != 200:
                    break
                next_list, _ = _extract_catalog_products(p_resp.text)
                added = 0
                for p in next_list:
                    pid = p.get("id") if isinstance(p, dict) else None
                    if pid and pid not in products_by_id:
                        products_by_id[pid] = p
                        added += 1
                if added == 0:
                    break
            except Exception as pe:
                logger.warning(f"Error fetching Heaven Can Wait page {page}: {pe}")
                break
            page += 1

        candidates = [
            p for p in products_by_id.values()
            if "ADOPTED" not in str(p.get("ribbon") or "").upper()
        ]

        if candidates:
            with ThreadPoolExecutor(max_workers=6) as executor:
                results = list(executor.map(_fetch_hcw_detail, candidates))
            cats = [c for c in results if c is not None]

    except Exception as e:
        logger.error(f"Error scraping Heaven Can Wait Animal Rescue Foundation: {e}")

    return cats
