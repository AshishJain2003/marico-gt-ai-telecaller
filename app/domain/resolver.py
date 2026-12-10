"""Product resolver. Input: English/Hinglish-normalised phrase from the LLM."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from rapidfuzz import fuzz

from app.config import ROOT
from app.domain.repo import Product, Repo

ALIASES = yaml.safe_load((ROOT / "data" / "aliases.yaml").read_text())
UNIT_FACTORS = {"ml": ("ml", 1), "l": ("ml", 1000), "ltr": ("ml", 1000), "litre": ("ml", 1000), "liter": ("ml", 1000),
                "litres": ("ml", 1000), "liters": ("ml", 1000), "g": ("g", 1), "gm": ("g", 1), "gms": ("g", 1),
                "gram": ("g", 1), "grams": ("g", 1), "kg": ("g", 1000), "kilo": ("g", 1000), "kgs": ("g", 1000)}
SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ml|ltr|litres|liters|litre|liter|l|kgs|kg|kilo|grams|gram|gms|gm|g)?\b")


@dataclass
class Resolution:
    status: str  # RESOLVED | AMBIGUOUS | NOT_FOUND
    candidates: list[Product] = field(default_factory=list)
    clarify_hint: str = ""
    assumption: str = ""


def _norm(s: str) -> str:
    s = s.lower().replace("-", " ")
    s = re.sub(r"[^\w\s.ऀ-෿]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


class ProductResolver:
    def __init__(self, repo: Repo):
        self.repo = repo
        self.brand_aliases = {b: [_norm(a) for a in al] for b, al in ALIASES["brands"].items()}
        self.variants = sorted(ALIASES["variants"].items(), key=lambda kv: -len(kv[0]))
        self.plain = {s for v in ALIASES["plain_default"].values() for s in v}
        self.size_words = {k: [_norm(w) for w in v] for k, v in ALIASES["size_words"].items()}

    def _brand(self, q: str) -> str | None:
        for b, als in self.brand_aliases.items():
            for a in als:
                if re.search(rf"(?<!\w){re.escape(a)}(?!\w)", q):
                    return b
        tokens = q.split()
        best, best_score = None, 0
        for b, als in self.brand_aliases.items():
            for a in als:
                n = len(a.split())
                for i in range(len(tokens) - n + 1):
                    sc = fuzz.ratio(" ".join(tokens[i:i + n]), a)
                    if sc > best_score:
                        best, best_score = b, sc
        return best if best_score >= 85 else None

    def resolve(self, query: str, retailer_id: str | None = None) -> Resolution:
        q = _norm(query)
        brand = self._brand(q)
        cands = list(self.repo.products.values())
        if brand:
            cands = [p for p in cands if p.brand.lower() == brand]

        rest = q
        variant_hit = False
        for phrase, skus in self.variants:
            if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", rest):
                if phrase == "oil" and variant_hit:
                    continue
                cands = [p for p in cands if p.sku_id in skus]
                rest = re.sub(rf"(?<!\w){re.escape(phrase)}(?!\w)", " ", rest)
                variant_hit = True
        if not brand and not variant_hit:
            return Resolution("NOT_FOUND", clarify_hint="Not a Marico product in our range.")
        if "bottle" in q.split():
            cands = [p for p in cands if p.pack_unit == "ml"] or cands

        explicit_size = False
        size_note = ""
        sizes = [(float(m.group(1)), m.group(2)) for m in SIZE_RE.finditer(rest)]
        with_unit = [(v, u) for v, u in sizes if u]
        if with_unit:
            v, u = with_unit[0]
            base, f = UNIT_FACTORS[u]
            filtered = [p for p in cands if p.pack_unit == base and abs(p.pack_value - v * f) < 1e-6]
            if filtered:
                explicit_size = True
                cands = filtered
            else:
                size_note = (f"No {v:g} {u} pack exists (the size may be a total quantity); "
                             "offer the available packs.")
        elif sizes:
            v = sizes[0][0]
            filtered = [p for p in cands if abs(p.pack_value - v) < 1e-6 or abs(p.pack_value - v * 1000) < 1e-6]
            if filtered:
                explicit_size = True
                cands = filtered
        else:
            words = set(rest.split())
            for kind, ws in self.size_words.items():
                if words & set(ws) and cands:
                    vals = sorted({p.pack_value for p in cands})
                    target = {"small": vals[0], "big": vals[-1], "medium": vals[len(vals) // 2]}[kind]
                    cands = [p for p in cands if p.pack_value == target]
                    break

        if not cands:
            return Resolution("NOT_FOUND", clarify_hint="No pack of that size; offer the available packs.")

        owned = self.repo.owned_skus(retailer_id) if retailer_id else set()
        cands.sort(key=lambda p: (p.sku_id not in owned, p.sku_id not in self.plain, p.pack_value, p.sku_id))
        if len(cands) == 1:
            return Resolution("RESOLVED", cands, clarify_hint=size_note)
        if explicit_size and not variant_hit:
            plain = [p for p in cands if p.sku_id in self.plain]
            if len(plain) == 1:
                return Resolution("RESOLVED", plain, assumption="Assumed the regular variant; confirm it in passing.")
        sizes_differ = len({p.pack_value for p in cands}) > 1
        names_differ = len({p.product_name for p in cands}) > 1
        hint = ("Ask which pack size" if sizes_differ and not names_differ else
                "Ask which variant" if names_differ and not sizes_differ else "Ask which product and pack")
        return Resolution("AMBIGUOUS", cands[:3], clarify_hint=(size_note + " " if size_note else "") + hint
                          + f" ({len(cands)} matches).")
