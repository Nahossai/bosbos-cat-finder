import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

TAILSTOTELL_URL = "https://24petconnect.com/PP3482?at=CAT"
BASE_URL = "https://24petconnect.com"
SHELTER_NAME = "Tails to Tell Animal Rescue Shelter"
SHELTER_LOCATION = "1017 Hammond Ave, Crossfield, AB (~25 min N of Calgary)"
SHELTER_PHONE = "(403) 946-0400"
SOURCE_TYPE = "Cat-Only Rescue Shelter"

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


def _normalize_photo_url(src: str) -> str:
    if not src:
        return ""
    src = src.strip()
    if not src or "no_pic" in src.lower():
        return ""
    if src.startswith("http://") or src.startswith("https://"):
        return src
    if src.startswith("//"):
        return f"https:{src}"
    return urljoin(BASE_URL, src)


def _fetch_tailstotell_detail(cat: dict) -> dict:
    """
    Fetches the detail page for a Tails to Tell cat on 24Petconnect to extract
    biography text (og:description / Description / More Info) and all photo URLs.
    """
    aid = cat.get("raw_id")
    detail_url = cat.get("adoption_url")

    try:
        if aid and detail_url:
            resp = requests.get(detail_url, headers=HEADERS, timeout=15)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")

                # Extract full bio from Description + More Info when available,
                # falling back to og:description.
                desc_el = soup.select_one("div.line_Description span.text_Description")
                more_el = soup.select_one("div.line_MoreInfo span.text_MoreInfo")
                og_meta = soup.find("meta", property="og:description")

                desc_text = (
                    html.unescape(re.sub(r"\s+", " ", desc_el.get_text(" ", strip=True))).strip()
                    if desc_el
                    else ""
                )
                more_text = (
                    html.unescape(re.sub(r"\s+", " ", more_el.get_text(" ", strip=True))).strip()
                    if more_el
                    else ""
                )
                og_text = (
                    html.unescape(re.sub(r"\s+", " ", og_meta["content"])).strip()
                    if og_meta and og_meta.get("content")
                    else ""
                )

                bio_parts = []
                lead = desc_text or og_text
                if lead:
                    bio_parts.append(lead)
                if more_text and more_text not in lead:
                    bio_parts.append(more_text)
                if bio_parts:
                    combined_bio = re.sub(r"\s+", " ", " ".join(bio_parts)).strip()
                    if combined_bio:
                        cat["bio"] = combined_bio

                if "adoption pending" in cat.get("bio", "").lower():
                    cat["personality"] = "Adoption Pending"

                # Extract /image/ or petango.com/photos/ URLs from detail page
                photos = list(cat.get("images", []))
                for img in soup.find_all("img"):
                    src = (img.get("src") or "").strip()
                    src_lower = src.lower()
                    if "/image/" in src_lower or "petango.com/photos/" in src_lower:
                        full_src = _normalize_photo_url(src)
                        if full_src and full_src not in photos:
                            photos.append(full_src)

                cat["images"] = photos
                cat["image_url"] = photos[0] if photos else ""
                cat["photos_count"] = len(photos)
    except Exception as e:
        logger.warning(f"Could not fetch Tails to Tell detail page for {cat.get('name')} ({aid}): {e}")
    finally:
        cat.pop("raw_id", None)

    return cat


def scrape_tailstotell_cats() -> list[dict]:
    """
    Scrapes adoptable cats from Tails to Tell Animal Rescue Shelter (24Petconnect PP3482).
    Follows all MoreAnimals pagination pages, parses div.gridResult items, and concurrently
    enriches records from /DetailsMain/PP3482/<aid>.
    Returns a list of standardized cat dictionaries adhering to the PROJECT.md contract.
    """
    cats: list[dict] = []
    seen_ids: set[str] = set()
    urls_to_scrape: list[str] = [TAILSTOTELL_URL]
    visited_urls: set[str] = set()
    max_pages = 25

    try:
        idx_pos = 0
        while idx_pos < len(urls_to_scrape) and idx_pos < max_pages:
            page_url = urls_to_scrape[idx_pos]
            idx_pos += 1
            if page_url in visited_urls:
                continue
            visited_urls.add(page_url)

            try:
                resp = requests.get(page_url, headers=HEADERS, timeout=20)
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "html.parser")
            except Exception as pe:
                logger.warning(f"Could not fetch Tails to Tell page {page_url}: {pe}")
                if idx_pos == 1:
                    return []
                continue

            # Discover pagination pages (MoreAnimals('<nonneg_index>', 'PP3482', 'CAT'))
            page_links = soup.select(
                "ul.pagination li.page-item span.page-link[onclick*='MoreAnimals']"
            )
            for pl in page_links:
                onclick = pl.get("onclick", "")
                m = re.search(
                    r"MoreAnimals\(\s*['\"]?(\d+)['\"]?\s*,\s*['\"]?([^'\"]+)['\"]?\s*,\s*['\"]?([^'\"]+)['\"]?\s*\)",
                    onclick,
                )
                if m:
                    offset, url_name, at_val = m.groups()
                    if int(offset) <= 0:
                        continue
                    p_url = f"{BASE_URL}/{url_name.strip()}?index={offset}&at={at_val.strip()}"
                    if p_url not in urls_to_scrape and p_url not in visited_urls:
                        urls_to_scrape.append(p_url)

            grid_items = soup.select("div.gridResult")
            for div in grid_items:
                aid = div.get("id", "").replace("Result_", "").strip()
                if not aid:
                    onclick = div.get("onclick", "")
                    m = re.search(
                        r"Details\([^,]+,\s*[^,]+,\s*['\"]([^'\"]+)['\"]", onclick
                    )
                    if m:
                        aid = m.group(1).strip()
                if not aid or aid in seen_ids:
                    continue
                seen_ids.add(aid)

                # Animal type filter
                atype_el = div.select_one("div.line_Animaltype span.text_Animaltype")
                atype_str = atype_el.get_text(strip=True).lower() if atype_el else "cat"
                if "cat" not in atype_str:
                    continue

                # Name (strip trailing '(2000354168)' or '(A123456)' ID suffix)
                name_el = div.select_one("div.line_Name span.text_Name")
                raw_name = html.unescape(name_el.get_text(strip=True)) if name_el else aid
                clean_name = re.sub(
                    rf"\s*\({re.escape(aid)}\)\s*$", "", raw_name, flags=re.I
                ).strip()
                clean_name = re.sub(r"\s*\([A-Za-z]?\d+\)\s*$", "", clean_name).strip()
                if not clean_name:
                    clean_name = raw_name.strip() or aid

                # Sex normalized strictly to Female / Male / Unknown
                gender_el = div.select_one("div.line_Gender span.text_Gender")
                gender_raw = gender_el.get_text(strip=True) if gender_el else ""
                gender_lower = gender_raw.lower()
                if "female" in gender_lower:
                    sex = "Female"
                elif "male" in gender_lower:
                    sex = "Male"
                else:
                    sex = "Unknown"

                # Age
                age_el = div.select_one("div.line_Age span.text_Age")
                age_str = age_el.get_text(strip=True) if age_el else "Unknown"
                if not age_str:
                    age_str = "Unknown"

                # Breed
                breed_el = div.select_one("div.line_Breed span.text_Breed")
                breed = breed_el.get_text(strip=True) if breed_el else "Domestic Shorthair"
                if not breed:
                    breed = "Domestic Shorthair"

                # Primary image from grid card
                img_el = div.select_one("img")
                raw_img = img_el.get("src", "") if img_el else ""
                img_src = _normalize_photo_url(raw_img)
                photos = [img_src] if img_src else []

                detail_url = f"{BASE_URL}/DetailsMain/PP3482/{aid}"
                fallback_bio = (
                    f"{clean_name} is a {sex.lower()} {breed} ({age_str}) currently "
                    f"available for adoption at {SHELTER_NAME}."
                )

                cats.append(
                    {
                        "id": f"ttt_{aid.lower()}",
                        "raw_id": aid,
                        "name": clean_name,
                        "shelter": SHELTER_NAME,
                        "shelter_location": SHELTER_LOCATION,
                        "shelter_phone": SHELTER_PHONE,
                        "sex": sex,
                        "age_str": age_str,
                        "breed": breed,
                        "personality": "Available for Adoption",
                        "image_url": photos[0] if photos else "",
                        "images": photos,
                        "photos_count": len(photos),
                        "bio": fallback_bio,
                        "adoption_url": detail_url,
                        "source_type": SOURCE_TYPE,
                    }
                )

        if cats:
            with ThreadPoolExecutor(max_workers=6) as executor:
                cats = list(executor.map(_fetch_tailstotell_detail, cats))

    except Exception as e:
        logger.error(f"Error scraping {SHELTER_NAME}: {e}")

    # Guarantee exact schema keys and no stray raw_id
    sanitized: list[dict] = []
    for cat in cats:
        cat.pop("raw_id", None)
        photos = [u for u in (cat.get("images") or []) if isinstance(u, str) and u]
        cat["images"] = photos
        cat["image_url"] = photos[0] if photos else ""
        cat["photos_count"] = len(photos)
        sanitized.append({k: cat[k] for k in _REQUIRED_KEYS})

    return sanitized
