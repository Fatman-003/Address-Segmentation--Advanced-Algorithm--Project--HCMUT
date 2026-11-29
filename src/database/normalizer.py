import unicodedata
from typing import Literal


Category = Literal["street", "ward", "province"]
CATEGORIES: tuple[Category, ...] = ("street", "ward", "province")


def normalize_key(text: str) -> str:
    if not isinstance(text, str):
        raise TypeError("normalize_key expects str")
    folded = text.casefold().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", folded)
    unaccented = "".join(char for char in decomposed if unicodedata.category(char) != "Mn")
    return " ".join(unaccented.split())
