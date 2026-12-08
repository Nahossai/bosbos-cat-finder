import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

AUTHKEY = "x5f30oscjcbuiji6hkjx6rxfs7prkxcs0vhlx18b7777wpmvvq"
CARS_SEARCH_URL = (
    "https://ws.petango.com/webservices/adoptablesearch/wsAdoptableAnimals2.aspx"
    f"?species=Cat&gender=A&agegroup=All&location=&site=&onhold=A&orderby=ID"
    f"&colnum=3&css=&authkey={AUTHKEY}&recAmount=&detailsInPopup=Yes"
    f"&featuredPet=Exclude&stageID="
)
CARS_DETAIL_BASE = "https://ws.petango.com/webservices/adoptablesearch/wsAdoptableAnimalDetails2.aspx"

SHELTER_NAME = "Calgary Animal Rescue Society (CARS)"
SHELTER_LOCATION = "Calgary, AB"
SHELTER_PHONE = "(403) 816-0759"
SOURCE_TYPE = "Foster-Based Rescue"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def _normalize_photo_url(raw_url: str) -> str:
    """Normalizes Petango image URLs (handling // and malformed https:http://)."""
    if not raw_url:
        return ""
    url = raw_url.strip()
    if url.startswith("https:http://"):
        url = "https://" + url[len("https:http://"):]
    elif url.startswith("https:https://"):
        url = url[len("https:"):]
    elif url.startswith("//"):
        url = "https:" + url
    return url


def _normalize_sex(raw_sex: str) -> str:
    """Normalizes Petango gender strings like 'Female/Spayed' or 'Male/Neutered'."""
    low = (raw_sex or "").strip().lower()
    if re.search(r"\bfemale\b", low):
        return "Female"
    if re.search(r"\bmale\b", low):
        return "Male"
    return "Unknown"


def _clean_text(text: str) -> str:
    """Normalizes whitespace and HTML entities."""
    if not text:
        return ""
    return html.unescape(re.sub(r"\s+", " ", text)).strip()


def _filter_photos(photos: list[str]) -> list[str]:
    """Removes Photo-Not-Available placeholders when real photos exist (or returns real photos)."""
    unique = []
    for p in photos:
        norm = _normalize_photo_url(p)
        if norm and norm.startswith("http") and norm not in unique:
            unique.append(norm)

    real_photos = [p for p in unique if "photo-not-available" not in p.lower()]
    return real_photos


def _fetch_cars_detail(item: dict) -> dict | None:
    """Fetches the Petango detail page for a CARS cat to extract full bio, color, and photos."""
    animal_id = item.pop("_animal_id", "")
    photos = list(item.get("images") or [])
    breed = item.get("breed", "Domestic Shorthair")
    bio = item.get("bio", "")

    if animal_id:
        detail_url = f"{CARS_DETAIL_BASE}?id={animal_id}&css=&authkey={AUTHKEY}"
        try:
            resp = requests.get(detail_url, headers=HEADERS, timeout=15)
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "html.parser")

                species_el = soup.select_one("#lblSpecies")
                if species_el:
                    sp = species_el.get_text(strip=True).lower()
                    if sp and "cat" not in sp:
                        return None

                sex_el = soup.select_one("#lbSex")
                if sex_el and sex_el.get_text(strip=True):
                    parsed_sex = _normalize_sex(sex_el.get_text(strip=True))
                    if parsed_sex != "Unknown":
                        item["sex"] = parsed_sex

                age_el = soup.select_one("#lbAge")
                if age_el and age_el.get_text(strip=True):
                    item["age_str"] = _clean_text(age_el.get_text(" ", strip=True))

                breed_el = soup.select_one("#lbBreed")
                if breed_el and breed_el.get_text(strip=True):
                    breed = _clean_text(breed_el.get_text(" ", strip=True))

                color_el = soup.select_one("#lblColor")
                color = _clean_text(color_el.get_text(" ", strip=True)) if color_el else ""
                if color and color.lower() not in breed.lower():
                    breed = f"{breed} ({color})"

                desc_el = soup.select_one("#lbDescription")
                if desc_el and desc_el.get_text(strip=True):
                    bio = _clean_text(desc_el.get_text(" ", strip=True))
                else:
                    og_desc = soup.find("meta", property="og:description")
                    if og_desc and og_desc.get("content"):
                        bio = _clean_text(og_desc["content"])

                # Extract all animal photos from detail page
                main_img = soup.select_one("#imgAnimalPhoto")
                if main_img and main_img.get("src"):
                    photos.append(main_img["src"])

                for a_photo in soup.select("#plPhotos a"):
                    href = a_photo.get("href", "")
                    if href and "petango.com/photos/" in href.lower():
                        photos.append(href)
                    onclick = a_photo.get("onclick", "")
                    m_photo = re.search(r"loadPhoto\(['\"]([^'\"]+)['\"]\)", onclick)
                    if m_photo:
                        photos.append(m_photo.group(1))

                for img in soup.find_all("img"):
                    src = img.get("src", "")
                    if "petango.com/photos/" in src.lower():
                        photos.append(src)

        except Exception as e:
            logger.warning(f"Could not fetch CARS detail page for {item.get('name')} ({animal_id}): {e}")

    cleaned_photos = _filter_photos(photos)
    item["breed"] = breed
    item["images"] = cleaned_photos
    item["image_url"] = cleaned_photos[0] if cleaned_photos else ""
    item["photos_count"] = len(cleaned_photos)
    item["bio"] = (
        bio
        if bio
        else f"{item['name']} is a {item['sex'].lower()} {breed} ({item['age_str']}) available for adoption through {SHELTER_NAME}."
    )
    return item


def scrape_cars_cats() -> list[dict]:
    """
    Scrapes adoptable cats from Calgary Animal Rescue Society (CARS) via Petango.
    Concurrently fetches detail pages for full bios, colors, and multi-photo galleries.
    Returns a list of standardized cat dictionaries adhering to PROJECT.md.
    """
    cats = []
    raw_items = []
    seen_ids = set()

    try:
        resp = requests.get(CARS_SEARCH_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        cards = soup.select("div.list-item")
        for card in cards:
            id_el = card.select_one(".list-animal-id")
            animal_id = id_el.get_text(strip=True) if id_el else ""
            if not animal_id:
                link_el = card.select_one("a[href*='wsAdoptableAnimalDetails2.aspx']")
                href = link_el.get("href", "") if link_el else ""
                m_id = re.search(r"[?&]id=(\d+)", href)
                if m_id:
                    animal_id = m_id.group(1)

            if not animal_id or animal_id in seen_ids:
                continue

            species_el = card.select_one(".list-animal-species")
            species_txt = species_el.get_text(strip=True).lower() if species_el else "cat"
            if species_txt and "cat" not in species_txt:
                continue

            seen_ids.add(animal_id)

            name_el = card.select_one(".list-animal-name")
            name = _clean_text(name_el.get_text(" ", strip=True)) if name_el else animal_id
            if not name:
                name = animal_id

            sex_el = card.select_one(".list-animal-sexSN")
            sex = _normalize_sex(sex_el.get_text(" ", strip=True) if sex_el else "")

            breed_el = card.select_one(".list-animal-breed")
            breed = _clean_text(breed_el.get_text(" ", strip=True)) if breed_el else "Domestic Shorthair"
            if not breed:
                breed = "Domestic Shorthair"

            age_el = card.select_one(".list-animal-age")
            age_str = _clean_text(age_el.get_text(" ", strip=True)) if age_el else "Unknown"
            if not age_str:
                age_str = "Unknown"

            img_el = card.select_one(".list-animal-photo, img")
            list_img = _normalize_photo_url(img_el.get("src", "") if img_el else "")
            initial_photos = [list_img] if list_img and "photo-not-available" not in list_img.lower() else []

            adoption_url = f"{CARS_DETAIL_BASE}?id={animal_id}&css=&authkey={AUTHKEY}"

            raw_items.append({
                "id": f"cars_{animal_id.lower()}",
                "_animal_id": animal_id,
                "name": name,
                "shelter": SHELTER_NAME,
                "shelter_location": SHELTER_LOCATION,
                "shelter_phone": SHELTER_PHONE,
                "sex": sex,
                "age_str": age_str,
                "breed": breed,
                "personality": "Available for Adoption",
                "image_url": initial_photos[0] if initial_photos else "",
                "images": initial_photos,
                "photos_count": len(initial_photos),
                "bio": "",
                "adoption_url": adoption_url,
                "source_type": SOURCE_TYPE,
            })

        if raw_items:
            with ThreadPoolExecutor(max_workers=6) as executor:
                results = list(executor.map(_fetch_cars_detail, raw_items))
            cats = [c for c in results if c is not None]

    except Exception as e:
        logger.error(f"Error scraping Calgary Animal Rescue Society (CARS): {e}")

    return cats
