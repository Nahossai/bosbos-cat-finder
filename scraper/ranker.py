import re

BRIGHT_WHITE_KEYWORDS = [
    "white", "cream", "flame point", "lynx point", "lilac point", "colorpoint", 
    "seal point", "ivory", "peach", "buff", "champagne", "snow", "pearl", "blonde"
]

TRUE_BRIGHT_WHITE_PATTERNS = [
    re.compile(r"\bpure white\b"),
    re.compile(r"\ball white\b"),
    re.compile(r"\bsolid white\b"),
    re.compile(r"\bmostly white\b"),
    re.compile(r"\bcream"),
    re.compile(r"\bflame point"),
    re.compile(r"\blynx point"),
    re.compile(r"\blilac point"),
    re.compile(r"\bcolor ?point"),
    re.compile(r"\bseal point"),
    re.compile(r"\bivory\b"),
    re.compile(r"\bpeach"),
    re.compile(r"\bbuff\b"),
    re.compile(r"\bchampagne"),
    re.compile(r"\bsnow"),
    re.compile(r"\bpearl"),
    re.compile(r"\bblond"),
]

STANDALONE_WHITE_COAT_RE = re.compile(r"\bwhite (?:short ?hair|long ?hair|domestic)\b")
BICOLOR_PREFIX_RE = re.compile(
    r"\b(?:black|tabby|grey|gray|orange|ginger|tortie|torbie|tortoiseshell|calico|brown)(?:\s*,\s*|\s+)(?:(?:and|&|with)\s+)?$"
)

MINOR_WHITE_MODIFIER_PATTERNS = [
    re.compile(r"\b(?:black|tabby|grey|gray|orange|ginger|tortie|torbie|tortoiseshell)(?:,\s*(?:(?:and|&)\s+)?|\s+(?:(?:and|&|with)\s+)?)white\b"),
    re.compile(r"\bbrown tabby\b"),
    re.compile(r"\bblack (?:coat|kitten|cat|fur|shorthair|longhair|short hair|long hair)\b"),
    re.compile(r"\ball black\b"),
    re.compile(r"\bwhite (?:chest|patch|patches|paws?|locket|toes?|bib|chin|tips?|tipped|belly|tummy|socks?|mittens?|mitts?|boots?|spots?|blaze|whiskers?|streaks?|markings?|nose|muzzle)\b"),
    re.compile(r"\b(?:calico|torbie|tortie|tortoiseshell|bicolor|bi color|tuxedo)\b"),
]

BRIGHT_ACCENT_KEYWORDS = [
    "calico", "torbie", "silver", "light grey", "light gray", "orange and white",
    "ginger and white", "bicolor", "bi-color", "tuxedo", "pastel"
]

CUTE_KEYWORDS = [
    "cuddle", "cuddly", "sweet", "sweetest", "tiny", "little", "purr", "purring",
    "big eyes", "playful", "adorable", "gentle", "fluffy", "soft", "snuggle",
    "snuggles", "baby", "cozy", "friendly", "affectionate", "loving", "cute"
]

def parse_age_to_weeks(age_str: str):
    """
    Parses a string like '18 weeks', '2 Months', '4 months 3 days', '8 wks' into a float representing weeks.
    Returns None if cannot parse or age is unknown/adult.
    """
    if age_str is None:
        return None
    
    text = str(age_str).lower().strip()
    if not text:
        return None

    # Reject negative ages (e.g. "-5 weeks", "-2 months", "-10 days")
    # Allow ranges like "6-8 weeks" or "6 - 8 weeks"
    range_cleaned = re.sub(r"\d+\s*-\s*\d+", "", text)
    if re.search(r"-\s*\d+", range_cleaned):
        return None
    
    # Check for years first - any year is > 20 weeks
    if "year" in text or "yr" in text:
        return 999.0

    # Check for 4-digit past birth years (e.g. 1990..2025)
    year_match = re.search(r"\b(\d{4})\b", text)
    if year_match:
        year = int(year_match.group(1))
        if 1990 <= year <= 2025:
            return 999.0
    
    total_weeks = 0.0
    found = False
    
    # Check months
    m_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:month|mo)", text)
    if m_match:
        total_weeks += float(m_match.group(1)) * 4.33
        found = True
        
    # Check weeks
    w_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:week|wk)", text)
    if w_match:
        total_weeks += float(w_match.group(1))
        found = True
        
    # Check days
    d_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:day)", text)
    if d_match:
        total_weeks += float(d_match.group(1)) / 7.0
        found = True
        
    if found:
        return round(total_weeks, 1)
        
    # If the text just has a number and mentions kitten
    if "kitten" in text or "baby" in text:
        num_match = re.search(r"\b(\d+)\b", text)
        if num_match:
            n = float(num_match.group(1))
            if n <= 20: # probably weeks
                return n
            
    return None

def calculate_bosbos_score(cat: dict) -> dict:
    """
    Evaluates a cat against Bosbos criteria:
    - Female strictly (dropped if not female)
    - Age <= 20 weeks (the younger the better)
    - White / Bright colors preferred
    - Cute features & affectionate personality

    Returns a dict with:
    - is_match: bool
    - score: int (0 to 100)
    - age_weeks: float or None
    - color_category: str
    - cute_tags: list[str]
    - score_breakdown: dict
    """
    if not isinstance(cat, dict):
        return {
            "is_match": False,
            "reason": "Invalid cat record",
            "score": 0,
            "age_weeks": None
        }

    raw_sex = str(cat.get("sex") or "").strip().lower()
    is_male = bool(re.search(r"\bmale\b", raw_sex) or raw_sex == "m")
    is_female = not is_male and bool("female" in raw_sex or raw_sex == "f" or re.search(r"\bf\b", raw_sex))
    if not is_female:
        return {
            "is_match": False,
            "reason": f"Not female (sex: {cat.get('sex')})",
            "score": 0,
            "age_weeks": None
        }
        
    age_str = str(cat.get("age") or cat.get("age_str") or "")
    age_weeks = parse_age_to_weeks(age_str)
    
    # Hard filter: must be <= 20.5 weeks
    if age_weeks is None:
        # Check if labeled explicitly as kitten without age
        bio_text = str(cat.get("bio") or "")
        breed_text = str(cat.get("breed") or "")
        if "kitten" in (bio_text + " " + breed_text).lower():
            age_weeks = 12.0 # estimate standard kitten
        else:
            return {
                "is_match": False,
                "reason": "Unknown or unparseable age",
                "score": 0,
                "age_weeks": None
            }
            
    if age_weeks > 20.5:
        return {
            "is_match": False,
            "reason": f"Older than 20 weeks ({age_weeks} wks)",
            "score": 0,
            "age_weeks": age_weeks
        }
        
    # --- 1. Age Youth Score (Max 40 pts) ---
    # The younger the better!
    if age_weeks <= 9.0:
        age_score = 40
    elif age_weeks <= 12.0:
        age_score = 36
    elif age_weeks <= 15.0:
        age_score = 30
    elif age_weeks <= 18.0:
        age_score = 25
    else:
        age_score = 20
        
    # --- 2. Color / Coat Score (Max 40 pts) ---
    search_text = " ".join([
        str(cat.get("name") or ""),
        str(cat.get("breed") or ""),
        str(cat.get("colors") or ""),
        str(cat.get("bio") or "")
    ]).lower()
    normalized_color_text = re.sub(r"\s+", " ", re.sub(r"[-/]+", " ", search_text))
    
    color_category = "Standard"
    color_score = 10 # base
    
    # Check true top-tier bright/white keywords first
    for pattern in TRUE_BRIGHT_WHITE_PATTERNS:
        if pattern.search(normalized_color_text):
            color_score = 40
            color_category = "Bright White / Cream / Point"
            break

    if color_score < 40:
        for match in STANDALONE_WHITE_COAT_RE.finditer(normalized_color_text):
            if not BICOLOR_PREFIX_RE.search(normalized_color_text[:match.start()]):
                color_score = 40
                color_category = "Bright White / Cream / Point"
                break

    # Handle generic "white": guard against minor white markings or dark/tabby bicolor coats
    if color_score < 40 and re.search(r"\bwhite\b", normalized_color_text):
        has_minor_white_modifier = any(
            pattern.search(normalized_color_text) for pattern in MINOR_WHITE_MODIFIER_PATTERNS
        )
        if has_minor_white_modifier:
            color_score = 30
            color_category = "Pastel / Calico / Light Mix"
        else:
            color_score = 40
            color_category = "Bright White / Cream / Point"

    if color_score < 30:
        for kw in BRIGHT_ACCENT_KEYWORDS:
            if kw in search_text:
                color_score = 30
                color_category = "Pastel / Calico / Light Mix"
                break
                
    # --- 3. Cute Features & Personality (Max 20 pts) ---
    found_cute_tags = []
    for kw in CUTE_KEYWORDS:
        if kw in search_text:
            found_cute_tags.append(kw)
            
    cute_points = 10 + min(len(found_cute_tags) * 2, 10) # 10 to 20 pts
    
    total_score = min(age_score + color_score + cute_points, 100)
    
    return {
        "is_match": True,
        "score": total_score,
        "age_weeks": age_weeks,
        "color_category": color_category,
        "cute_tags": list(set(found_cute_tags))[:6],
        "score_breakdown": {
            "age_points": age_score,
            "color_points": color_score,
            "cute_points": cute_points
        }
    }
