"""Vietnamese customer gender & salutation detection combining Pancake profile + name heuristics."""

import re
import unicodedata
from typing import Dict, Optional, Tuple


def _fold(text: str) -> str:
    text = (text or "").replace("đ", "d").replace("Đ", "d")
    norm = unicodedata.normalize("NFKD", text)
    return re.sub(r"\s+", " ", norm.encode("ascii", "ignore").decode("ascii").lower()).strip()


_FEMALE_STRONG_MIDDLE = {"thi", "ngoc", "thu", "thuy", "thanh", "kim", "my", "bich", "kieu", "diem", "mong", "cam", "tuong"}
_MALE_STRONG_MIDDLE = {"van", "duc", "manh", "quoc", "dinh", "trung", "tien", "tuan", "xuan", "ba", "huu", "cong", "trong", "sy", "the"}

_FEMALE_GIVEN = {
    "lan", "huong", "trang", "linh", "thao", "phuong", "tram", "tam", "hang", "nhi",
    "vy", "dung", "loan", "tuyet", "hanh", "van", "mai", "oanh", "yen", "quynh",
    "hien", "nga", "chi", "nhung", "diep", "lien", "trinh", "hong", "ngan", "nhu",
    "nguyet", "hue", "hoa", "cuc", "truc", "dao", "le", "ly", "suong", "nhung",
    "my", "na", "mi", "thu", "thuy", "uyen", "vui", "xinh", "linda", "anna", "mary",
    "jenny", "emily", "helen", "sarah", "kathy", "katie", "alice", "sophia", "chloe",
    "kimanh", "minhanh", "lananh", "ngocanh", "phuonganh", "tramanh", "haanh",
}

_MALE_GIVEN = {
    "son", "toan", "huy", "tuan", "hung", "nam", "long", "quan", "hoang", "manh",
    "cuong", "thang", "dat", "tung", "trung", "kien", "phong", "viet", "thanh",
    "lam", "phuc", "tai", "hai", "quang", "cong", "trong", "nghia", "duc", "minh",
    "tri", "tin", "loc", "phat", "thinh", "khang", "khoa", "khoi", "vu", "vinh",
    "chien", "duy", "hiep", "hieu", "khai", "luan", "nhat", "phap", "quy", "sang",
    "sinh", "sy", "thach", "thien", "thuan", "tien", "tinh", "triet", "truong",
    "tuyen", "vuong", "chuong", "david", "john", "michael", "peter", "kevin", "alex",
    "tony", "daniel", "james", "robert", "henry", "chris",
}


def detect_customer_gender(
    customer_name: str = "",
    pancake_gender: Optional[str] = None,
    override_gender: Optional[str] = None,
) -> Dict[str, str]:
    """Detect gender ('male' | 'female' | 'unknown') and Vietnamese salutation ('anh' | 'chị' | 'anh/chị')."""
    if override_gender in ("male", "female"):
        g = override_gender
        return {
            "gender": g,
            "pronoun": "anh" if g == "male" else "chị",
            "short_pronoun": "a" if g == "male" else "c",
            "default_template": "/aa" if g == "male" else "/ac",
            "source": "manual_override",
        }

    folded = _fold(customer_name)
    tokens = [t for t in re.split(r"[^a-z]+", folded) if t]

    name_guess = "unknown"
    if tokens:
        # Check explicit prefixes like "Anh ..." / "Chị ..."
        if tokens[0] in ("anh", "mr", "chu", "bac"):
            name_guess = "male"
        elif tokens[0] in ("chi", "co", "ms", "mrs", "miss"):
            name_guess = "female"
        else:
            last = tokens[-1]
            middles = set(tokens[1:-1]) if len(tokens) >= 3 else set()
            if "thi" in tokens:
                name_guess = "female"
            elif "van" in middles and last not in _FEMALE_GIVEN:
                name_guess = "male"
            elif last in _FEMALE_GIVEN and last not in _MALE_GIVEN:
                name_guess = "female"
            elif last in _MALE_GIVEN and last not in _FEMALE_GIVEN:
                name_guess = "male"
            elif middles & _FEMALE_STRONG_MIDDLE and not (middles & _MALE_STRONG_MIDDLE):
                name_guess = "female"
            elif middles & _MALE_STRONG_MIDDLE and not (middles & _FEMALE_STRONG_MIDDLE):
                name_guess = "male"

    pg = (pancake_gender or "").strip().lower()
    if pg in ("male", "m", "nam"):
        pg = "male"
    elif pg in ("female", "f", "nu", "nữ"):
        pg = "female"
    else:
        pg = ""

    # Combine Pancake gender with Vietnamese name heuristic
    if pg and (name_guess == "unknown" or name_guess == pg):
        final_gender = pg
        source = "pancake_profile"
    elif pg and name_guess != pg:
        # When Vietnamese name has unmistakable marker like 'Thị' or 'Văn', trust name; otherwise trust Pancake
        if "thi" in tokens or ("van" in tokens[1:-1] if len(tokens) >= 3 else False):
            final_gender = name_guess
            source = "vietnamese_name_strong"
        else:
            final_gender = pg
            source = "pancake_profile"
    elif name_guess != "unknown":
        final_gender = name_guess
        source = "vietnamese_name"
    else:
        final_gender = "unknown"
        source = "unknown"

    if final_gender == "male":
        return {
            "gender": "male",
            "pronoun": "anh",
            "short_pronoun": "a",
            "default_template": "/aa",
            "source": source,
        }
    if final_gender == "female":
        return {
            "gender": "female",
            "pronoun": "chị",
            "short_pronoun": "c",
            "default_template": "/ac",
            "source": source,
        }
    return {
        "gender": "unknown",
        "pronoun": "anh/chị",
        "short_pronoun": "anh/chị",
        "default_template": "/ac",
        "source": "unknown",
    }
