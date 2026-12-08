import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import re
import html
import logging

logger = logging.getLogger(__name__)

AARCS_LIVE_URL = "https://aarcs.ca/adoptable-cats/"
AARCS_BASE_URL = "https://aarcs.ca"

SHELTER_NAME = "Alberta Animal Rescue Crew Society (AARCS)"
SHELTER_LOCATION = "5060 74 Avenue Southeast, Calgary, AB"
SHELTER_PHONE = "(403) 250-7377"

DESKTOP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://aarcs.ca/",
    "Sec-Ch-Ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin"
}

EXCLUDED_IMAGE_TERMS = (
    "logo",
    "icon",
    ".svg",
    "gender-",
    "age-",
    "adult-new",
    "young-new",
    "kitten-new",
    "star-icon",
    "wags-wish",
    "spinner",
    "placeholder",
)


def _is_valid_animal_photo(url: str) -> bool:
    """Checks that an image URL is a valid AARCS uploaded animal photo (excluding logos/icons/svg)."""
    if not url or not url.startswith("http"):
        return False
    low = url.lower()
    if any(term in low for term in EXCLUDED_IMAGE_TERMS):
        return False
    if "aarcs.ca" in low and "/wp-content/uploads/" not in low:
        return False
    return True


def _clean_card_name(raw_text: str) -> tuple[str, str]:
    """
    Parses card text to extract clean cat name and application status.
    Examples:
      'Pending Application | Elizabeth' -> ('Elizabeth', 'Pending Application')
      'NO FLAG | Charlie' -> ('Charlie', 'Available for Adoption')
    """
    unescaped = html.unescape(raw_text).strip()
    status = "Available for Adoption"

    if "pending application" in unescaped.lower():
        status = "Pending Application"

    cleaned = re.sub(
        r"\b(Pending Application|Cat of the Week!?|NO FLAG|FLAG)\b",
        "",
        unescaped,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"[\|\s]+", " ", cleaned).strip()

    return cleaned if cleaned else "AARCS Cat", status


def _compute_age_from_dob(dob_str: str) -> str:
    """
    Parses AARCS Estimated Date of Birth (e.g. 'December 2, 2024', 'September 10, 2026')
    and computes a ranker-friendly age string relative to datetime.now(timezone.utc).
    """
    if not dob_str:
        return "Unknown"

    clean_dob = re.sub(r"(\d+)(?:st|nd|rd|th)\b", r"\1", dob_str.strip(), flags=re.IGNORECASE)
    clean_dob = re.sub(r"\bSept\.?\b", "Sep", clean_dob, flags=re.IGNORECASE)
    clean_dob = re.sub(r"\s+", " ", clean_dob).strip()

    parsed_dt = None
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y", "%Y-%m-%d", "%B %Y", "%b %Y"):
        try:
            parsed_dt = datetime.strptime(clean_dob, fmt)
            break
        except ValueError:
            continue

    if parsed_dt is None:
        return "Unknown"

    dob_utc = parsed_dt.replace(tzinfo=timezone.utc)
    days = max(0, (datetime.now(timezone.utc) - dob_utc).days)

    if days < 150:
        return f"{max(1, round(days / 7))} weeks"
    elif days < 365:
        return f"{max(1, round(days / 30.44))} months"
    else:
        return f"{days // 365} years"


def _extract_aarcs_cats_from_html(html_text: str) -> list[dict]:
    """
    Extracts adoptable cats from AARCS HTML structure (td.many-animal-view).
    """
    soup = BeautifulSoup(html_text, "html.parser")
    cells = soup.find_all("td", class_="many-animal-view")
    cats = []
    seen_ids = set()

    for cell in cells:
        a_tag = cell.find("a")
        if not a_tag or not a_tag.get("href"):
            continue

        href = a_tag["href"]
        match_id = re.search(r"/animal/([^/]+)/?", href)
        if not match_id:
            continue

        raw_id = match_id.group(1).lower()
        cat_id = f"aarcs_{raw_id}"
        if cat_id in seen_ids:
            continue
        seen_ids.add(cat_id)

        raw_text = cell.get_text(" | ", strip=True)
        _, personality = _clean_card_name(raw_text)

        name_el = cell.select_one(".profile-name")
        if name_el and name_el.get_text(strip=True):
            name = html.unescape(name_el.get_text(strip=True))
        else:
            name, _ = _clean_card_name(raw_text)

        # Fallback sex from listing icons in case detail fetch fails
        card_sex = "Unknown"
        cell_imgs = cell.find_all("img")
        for cimg in cell_imgs:
            csrc = (cimg.get("src") or "").lower()
            if "gender-female" in csrc:
                card_sex = "Female"
                break
            elif "gender-male" in csrc:
                card_sex = "Male"
                break

        # Primary card image: prefer .animal-profile-img, fallback to valid animal image
        photos = []
        profile_img = cell.select_one(".animal-profile-img img")
        candidate_imgs = [profile_img] if profile_img else cell_imgs
        for img_tag in candidate_imgs:
            if not img_tag:
                continue
            src = urljoin(AARCS_BASE_URL, (img_tag.get("src") or "").strip())
            if _is_valid_animal_photo(src) and src not in photos:
                photos.append(src)
                break

        primary_image = photos[0] if photos else ""
        adoption_url = f"https://aarcs.ca/animal/{raw_id}/"
        bio = f"{name} is an adoptable cat in the care of {SHELTER_NAME}. Visit their profile at {adoption_url} to learn more or apply to adopt."

        cats.append({
            "id": cat_id,
            "name": name,
            "shelter": SHELTER_NAME,
            "shelter_location": SHELTER_LOCATION,
            "shelter_phone": SHELTER_PHONE,
            "sex": card_sex,
            "age_str": "Unknown",
            "breed": "Domestic Shorthair",
            "personality": personality,
            "image_url": primary_image,
            "images": photos,
            "photos_count": len(photos),
            "bio": bio,
            "adoption_url": adoption_url,
            "source_type": "Rescue Organization"
        })

    return cats


def _fetch_aarcs_detail(cat: dict) -> dict:
    """
    Fetches an AARCS animal detail page to extract sex, DOB-computed age,
    breed, current location, rich bio paragraphs, and all unique gallery photos.
    """
    detail_url = cat.get("adoption_url")
    if not detail_url:
        return cat

    try:
        resp = requests.get(detail_url, headers=DESKTOP_HEADERS, timeout=12)
        if resp.status_code != 200:
            logger.warning(f"AARCS detail page returned HTTP {resp.status_code} for {cat.get('id')}")
            return cat

        soup = BeautifulSoup(resp.text, "html.parser")

        # 1. Extract Basic Details key-value pairs
        details = {}
        notes_el = soup.select_one(".animal-basic-notes")
        if notes_el:
            for li in notes_el.find_all("li"):
                st = li.find("strong")
                if st:
                    label = st.get_text(" ", strip=True).rstrip(":").strip().lower()
                    full_li_text = li.get_text(" ", strip=True)
                    label_text = st.get_text(" ", strip=True)
                    val = full_li_text.replace(label_text, "", 1).strip()
                    if label and val:
                        details[label] = val

            # Regex fallback if Basic Details isn't structured with <li><strong>
            if not details:
                notes_text = notes_el.get_text("\n", strip=True)
                for key_pat in ["Sex", "Estimated Date of Birth", "Estimated Breed", "Current Location"]:
                    m = re.search(rf"{key_pat}:\s*(.+)", notes_text, re.IGNORECASE)
                    if m:
                        details[key_pat.lower()] = m.group(1).strip()

        # Sex
        raw_sex = details.get("sex", "")
        if "female" in raw_sex.lower():
            cat["sex"] = "Female"
        elif "male" in raw_sex.lower():
            cat["sex"] = "Male"
        elif raw_sex:
            cat["sex"] = "Unknown"

        # Estimated Date of Birth -> age_str
        dob_raw = details.get("estimated date of birth", "")
        computed_age = _compute_age_from_dob(dob_raw)
        if computed_age != "Unknown":
            cat["age_str"] = computed_age

        # Estimated Breed
        breed_raw = details.get("estimated breed", "").strip()
        if breed_raw:
            cat["breed"] = breed_raw

        # Current Location -> append to shelter_location
        loc_raw = details.get("current location", "").strip()
        if loc_raw:
            cat["shelter_location"] = f"{SHELTER_LOCATION} ({loc_raw})"

        # Pending Application check from detail banner (.et_pb_text_2)
        banner_el = soup.select_one(".et_pb_text_2")
        if banner_el and "pending" in banner_el.get_text(" ", strip=True).lower():
            cat["personality"] = "Pending Application"

        # 2. Extract rich bio paragraphs (main description before Basic Details)
        bio_text = ""
        bio_container = soup.select_one(".et_pb_text_3 .et_pb_text_inner")
        if not bio_container:
            # Fallback: find container with "My name is" heading
            h2_name = soup.find(lambda t: t.name in ["h2", "h3"] and "my name is" in t.get_text(strip=True).lower())
            if h2_name and h2_name.parent:
                bio_container = h2_name.parent

        if bio_container:
            parts = []
            for child in bio_container.children:
                if getattr(child, "name", None) in ["h1", "h2", "h3"] and "my name is" in child.get_text(strip=True).lower():
                    continue
                if hasattr(child, "get_text"):
                    txt = child.get_text(" ", strip=True)
                else:
                    txt = str(child).strip()
                if txt:
                    parts.append(txt)
            bio_text = " ".join(parts)
        else:
            # Fallback: collect paragraphs inside #animal-body / article before Basic Details
            body_root = soup.select_one("#animal-body") or soup.select_one("article") or soup
            parts = []
            for p in body_root.find_all("p"):
                if p.find_parent(class_="animal-basic-notes") or p.find_parent(class_="animal-bv-notes") or p.find_parent(class_="animal-fee-notes"):
                    continue
                txt = p.get_text(" ", strip=True)
                if not txt or "notice: javascript" in txt.lower() or "back to adoptable" in txt.lower():
                    continue
                if "basic details" in txt.lower():
                    break
                parts.append(txt)
            bio_text = " ".join(parts)

        bio_text = html.unescape(re.sub(r"\s+", " ", bio_text)).strip()
        if bio_text:
            cat["bio"] = bio_text

        # 3. Collect all unique aarcs.ca/wp-content/uploads/ animal photos
        photos = list(cat.get("images", []))
        slide_imgs = soup.select(".animal-slides img, img.animal-img")
        if not slide_imgs:
            body_scope = soup.select_one("#animal-body") or soup.select_one("article") or soup
            slide_imgs = [
                img for img in body_scope.find_all("img")
                if not img.find_parent(class_="et_post_meta_wrapper")
            ]

        for img in slide_imgs:
            src = (img.get("src") or "").strip()
            if not src:
                continue
            full_src = urljoin(detail_url, src)
            if _is_valid_animal_photo(full_src) and full_src not in photos:
                photos.append(full_src)

        cat["images"] = photos
        cat["image_url"] = photos[0] if photos else ""
        cat["photos_count"] = len(photos)

    except Exception as e:
        logger.warning(f"Error fetching AARCS detail page for {cat.get('id')}: {e}")

    return cat


def scrape_aarcs_cats() -> list[dict]:
    """
    Scrapes adoptable cats from Alberta Animal Rescue Crew Society (AARCS).
    Fetches https://aarcs.ca/adoptable-cats/ directly and enriches each cat
    concurrently from its https://aarcs.ca/animal/<raw_id>/ detail page.
    Returns [] if the live listing request fails or returns non-200.
    """
    try:
        resp = requests.get(AARCS_LIVE_URL, headers=DESKTOP_HEADERS, timeout=15)
        if resp.status_code != 200:
            logger.warning(f"Direct AARCS request returned HTTP {resp.status_code}; returning []")
            return []
        html_text = resp.text
    except Exception as e:
        logger.warning(f"Direct AARCS connection error: {e}; returning []")
        return []

    if not html_text:
        return []

    try:
        cats = _extract_aarcs_cats_from_html(html_text)
        if cats:
            with ThreadPoolExecutor(max_workers=8) as executor:
                cats = list(executor.map(_fetch_aarcs_detail, cats))
        return cats
    except Exception as pe:
        logger.error(f"Error parsing AARCS cats: {pe}")
        return []

