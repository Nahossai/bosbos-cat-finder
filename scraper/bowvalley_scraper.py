import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

BOWVALLEY_URL = "https://www.bowvalleyspca.org/adopt/cats/"
BASE_URL = "https://www.bowvalleyspca.org"
SHELTER_NAME = "Bow Valley SPCA"
SHELTER_LOCATION = "123 Bow Meadows Cres, Canmore, AB (~55 min W of Calgary)"
SHELTER_PHONE = "(403) 609-2022"
SOURCE_TYPE = "No-Kill SPCA"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}

_REQUIRED_KEYS = (
    "id",
    "name",
    "shelter",
    "shelter_location",
    "shelter_phone",
    "sex",
    "age_str",
    "breed",
    "personality",
    "image_url",
    "images",
    "photos_count",
    "bio",
    "adoption_url",
    "source_type",
)


def _normalize_sex(raw_sex: str) -> str:
    low = (raw_sex or "").strip().lower()
    if "female" in low or low == "f":
        return "Female"
    if "male" in low or low == "m":
        return "Male"
    return "Unknown"


def _normalize_media_url(url: str) -> str:
    if not url:
        return ""
    url = url.strip()
    if not url:
        return ""
    if url.startswith("http://") or url.startswith("https://"):
        return url
    if url.startswith("//"):
        return f"https:{url}"
    return urljoin(BASE_URL, url)


def _fetch_bowvalley_detail(item: dict) -> dict:
    """
    Fetches an individual Bow Valley SPCA cat detail page to extract
    ID, Gender, Age, Colour, Breed, Status, full bio, and full-res /media/images/ photos.
    """
    detail_url = item.get("adoption_url", "")
    slug = item.get("slug", "")
    base_img = item.get("base_img", "")
    animal_id = ""
    skip = False

    try:
        if detail_url and detail_url != BOWVALLEY_URL:
            resp = requests.get(detail_url, headers=HEADERS, timeout=15)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")

                # Parse summary table (ID, Gender, Age, Colour, Breed, Status, ...)
                info: dict[str, str] = {}
                for row in soup.select("table.animal-profile__info tr"):
                    lbl_el = row.select_one(".animal-profile__info-item-label")
                    val_el = row.select_one(".animal-profile__info-item-value")
                    if lbl_el and val_el:
                        lbl = lbl_el.get_text(" ", strip=True).rstrip(":").lower()
                        val = html.unescape(val_el.get_text(" ", strip=True)).strip()
                        if lbl:
                            info[lbl] = val

                animal_id = info.get("id", "").strip()
                status_val = info.get("status", "").strip().lower()
                if "adopted" in status_val:
                    skip = True

                if "pending" in status_val:
                    item["personality"] = "Adoption Pending"

                if info.get("gender"):
                    item["sex"] = _normalize_sex(info["gender"])

                if info.get("age"):
                    item["age_str"] = re.sub(r"\s+", " ", info["age"]).strip()

                breed_val = info.get("breed", "").strip() or item.get("breed", "Domestic Shorthair")
                colour_val = (info.get("colour") or info.get("color") or "").strip()
                if colour_val and colour_val.lower() not in breed_val.lower():
                    item["breed"] = f"{breed_val} ({colour_val})"
                else:
                    item["breed"] = breed_val

                # Full bio text from .animal-profile__description
                desc_el = soup.select_one(".animal-profile__description")
                if desc_el:
                    bio_text = html.unescape(
                        re.sub(r"\s+", " ", desc_el.get_text(separator=" ", strip=True))
                    ).strip()
                    if bio_text:
                        item["bio"] = bio_text

                # Full-resolution photos from gallery thumbs (/media/images/...width-1000...)
                photos: list[str] = []
                gallery = soup.select_one(".animal-profile__gallery") or soup
                for thumb in gallery.select("a.animal-profile__gallery-thumb[href]"):
                    href = thumb.get("href", "")
                    if "/media/" in href:
                        full_url = _normalize_media_url(href)
                        if full_url and full_url not in photos:
                            photos.append(full_url)

                # Fallback to primary photo or any /media/images/ img inside gallery
                if not photos:
                    for img in gallery.select(".animal-profile__primary-photo img, img"):
                        src = img.get("src", "")
                        if "/media/images/" in src:
                            full_url = _normalize_media_url(src)
                            if full_url and full_url not in photos:
                                photos.append(full_url)

                if photos:
                    item["images"] = photos
                    item["image_url"] = photos[0]
                    item["photos_count"] = len(photos)
    except Exception as e:
        logger.warning(f"Could not fetch Bow Valley SPCA detail page for {item.get('name')} ({detail_url}): {e}")

    # Fallback photo from listing card if detail fetch yielded none
    if not item.get("images") and base_img:
        item["images"] = [base_img]
        item["image_url"] = base_img
        item["photos_count"] = 1

    id_token = animal_id or slug or item.get("name", "cat")
    clean_token = re.sub(r"[^a-z0-9_-]+", "_", id_token.lower()).strip("_") or "cat"
    item["id"] = f"bvspca_{clean_token}"
    item["_skip"] = skip
    item.pop("slug", None)
    item.pop("base_img", None)
    return item


def scrape_bowvalley_cats() -> list[dict]:
    """
    Scrapes adoptable cats from Bow Valley SPCA (/adopt/cats/).
    Parses li.animal-summary-item cards and concurrently fetches each
    /adopt/cats/<slug>/ detail page for ID, Gender, Age, Colour, Breed, Status,
    bio, and full-res /media/images/ photos.
    Returns a list of standardized cat dictionaries adhering to the PROJECT.md contract.
    """
    raw_items: list[dict] = []

    try:
        resp = requests.get(BOWVALLEY_URL, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        items = soup.select("li.animal-summary-item")
        seen_urls: set[str] = set()

        for li in items:
            a_el = li.find("a", href=True)
            href = a_el["href"].strip() if a_el else ""
            detail_url = _normalize_media_url(href) if href else BOWVALLEY_URL
            if href and detail_url in seen_urls:
                continue
            if href:
                seen_urls.add(detail_url)

            slug = href.rstrip("/").split("/")[-1] if href else ""

            title_el = li.select_one(".animal-summary__title")
            name = html.unescape(title_el.get_text(strip=True)).strip() if title_el else "Unknown"
            if not name:
                name = "Unknown"

            if "been adopted" in name.lower():
                continue

            gender_el = li.select_one(".animal-summary__gender")
            gender_raw = gender_el.get_text(" ", strip=True) if gender_el else ""
            gender_raw = re.sub(r"^Gender:\s*", "", gender_raw, flags=re.I).strip()
            sex = _normalize_sex(gender_raw)

            age_el = li.select_one(".animal-summary__age")
            age_raw = age_el.get_text(" ", strip=True) if age_el else ""
            age_str = re.sub(r"^Age:\s*", "", age_raw, flags=re.I).strip() or "Unknown"

            img_el = li.select_one(".animal-summary__photo img") or li.find("img")
            base_img = _normalize_media_url(img_el.get("src", "")) if img_el else ""

            fallback_id = re.sub(r"[^a-z0-9_-]+", "_", (slug or name).lower()).strip("_") or "cat"
            fallback_bio = (
                f"{name} is a {sex.lower()} Domestic Shorthair ({age_str}) "
                f"currently available for adoption at {SHELTER_NAME}."
            )

            raw_items.append(
                {
                    "id": f"bvspca_{fallback_id}",
                    "name": name,
                    "shelter": SHELTER_NAME,
                    "shelter_location": SHELTER_LOCATION,
                    "shelter_phone": SHELTER_PHONE,
                    "sex": sex,
                    "age_str": age_str,
                    "breed": "Domestic Shorthair",
                    "personality": "Available for Adoption",
                    "image_url": "",
                    "images": [],
                    "photos_count": 0,
                    "bio": fallback_bio,
                    "adoption_url": detail_url,
                    "source_type": SOURCE_TYPE,
                    "slug": slug,
                    "base_img": base_img,
                }
            )

        if raw_items:
            with ThreadPoolExecutor(max_workers=6) as executor:
                enriched = list(executor.map(_fetch_bowvalley_detail, raw_items))
        else:
            enriched = []

    except Exception as e:
        logger.error(f"Error scraping {SHELTER_NAME}: {e}")
        return []

    cats: list[dict] = []
    seen_ids: set[str] = set()
    for item in enriched:
        if item.pop("_skip", False):
            continue
        item.pop("slug", None)
        item.pop("base_img", None)
        cat_id = item.get("id", "")
        if not cat_id or cat_id in seen_ids:
            continue
        seen_ids.add(cat_id)
        photos = [u for u in (item.get("images") or []) if isinstance(u, str) and u]
        item["images"] = photos
        item["image_url"] = photos[0] if photos else ""
        item["photos_count"] = len(photos)
        cats.append({k: item[k] for k in _REQUIRED_KEYS})

    return cats
