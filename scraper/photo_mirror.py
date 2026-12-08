import hashlib
import io
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, ImageOps
import requests

logger = logging.getLogger(__name__)

JSON_PATH = os.path.join(os.path.dirname(__file__), "..", "public", "data", "cats.json")
PHOTOS_DIR = os.path.join(os.path.dirname(__file__), "..", "public", "data", "photos")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
}

MAX_DIMENSION = (880, 880)
JPEG_QUALITY = 84
MIN_VALID_BYTES = 500


def _photo_filename(url: str) -> str:
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    return f"{digest}.jpg"


def _to_rgb_jpeg_bytes(raw_bytes: bytes) -> bytes:
    with Image.open(io.BytesIO(raw_bytes)) as opened:
        im = ImageOps.exif_transpose(opened)
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, (255, 255, 255))
            canvas.paste(rgba, mask=rgba.split()[3])
            im = canvas
        elif im.mode != "RGB":
            im = im.convert("RGB")

        resampling = getattr(Image, "Resampling", Image).LANCZOS
        im.thumbnail(MAX_DIMENSION, resampling)

        out = io.BytesIO()
        im.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        return out.getvalue()


def _download_and_save_photo(task: tuple[str, str]) -> tuple[str, bool]:
    url, dest_path = task
    if os.path.exists(dest_path) and os.path.getsize(dest_path) >= MIN_VALID_BYTES:
        return url, True

    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        if resp.status_code != 200 or not resp.content:
            logger.warning(f"Photo download returned HTTP {resp.status_code} for {url}")
            return url, False

        jpeg_bytes = _to_rgb_jpeg_bytes(resp.content)
        if len(jpeg_bytes) < MIN_VALID_BYTES:
            logger.warning(f"Converted JPEG too small ({len(jpeg_bytes)} bytes) for {url}")
            return url, False

        tmp_path = f"{dest_path}.tmp"
        with open(tmp_path, "wb") as f:
            f.write(jpeg_bytes)
        os.replace(tmp_path, dest_path)
        return url, True
    except Exception as exc:
        logger.warning(f"Could not mirror photo {url}: {exc}")
        return url, False


def mirror_shortlist_photos(json_path: str = JSON_PATH, photos_dir: str = PHOTOS_DIR) -> dict:
    """
    Downloads and optimizes photos for active shortlisted candidates in cats.json
    into public/data/photos/<sha1_16>.jpg, attaches `local_images` paths while
    preserving `image_url`, `images`, and `photos_count`, and prunes unreferenced
    images from photos_dir.
    """
    if not os.path.exists(json_path):
        logger.warning(f"Cannot mirror photos: {json_path} not found.")
        return {"mirrored": 0, "failed": 0, "pruned": 0}

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    cats = data.get("cats", [])
    os.makedirs(photos_dir, exist_ok=True)

    unique_urls: dict[str, str] = {}
    for cat in cats:
        raw_imgs = cat.get("images") or ([cat.get("image_url")] if cat.get("image_url") else [])
        for url in raw_imgs:
            if isinstance(url, str) and url.startswith(("http://", "https://")) and url not in unique_urls:
                unique_urls[url] = os.path.join(photos_dir, _photo_filename(url))

    url_success: dict[str, bool] = {}
    if unique_urls:
        tasks = list(unique_urls.items())
        with ThreadPoolExecutor(max_workers=8) as executor:
            for url, ok in executor.map(_download_and_save_photo, tasks):
                url_success[url] = ok

    referenced_files = set()
    mirrored_count = 0
    failed_count = 0

    for cat in cats:
        raw_imgs = cat.get("images") or ([cat.get("image_url")] if cat.get("image_url") else [])
        local_list = []
        for url in raw_imgs:
            if not isinstance(url, str) or not url:
                continue
            if url_success.get(url):
                fname = _photo_filename(url)
                referenced_files.add(fname)
                local_list.append(f"data/photos/{fname}")
                mirrored_count += 1
            else:
                local_list.append(url)
                if url.startswith(("http://", "https://")):
                    failed_count += 1
        cat["local_images"] = local_list

    pruned_count = 0
    for entry in os.listdir(photos_dir):
        if entry.endswith(".jpg") and entry not in referenced_files:
            try:
                os.remove(os.path.join(photos_dir, entry))
                pruned_count += 1
            except OSError as exc:
                logger.warning(f"Failed pruning {entry}: {exc}")

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    logger.info(
        f"Photo mirror complete: {mirrored_count} local images ready, "
        f"{failed_count} fallback remote URLs, {pruned_count} stale files pruned."
    )
    return {"mirrored": mirrored_count, "failed": failed_count, "pruned": pruned_count}
