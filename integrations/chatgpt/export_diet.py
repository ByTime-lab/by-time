"""Build the read-only adapter index from the desktop nutrition references. No user database."""
import json
import sys
from pathlib import Path


def export(folder):
    sys.path.insert(0, str(Path(folder).resolve()))
    from backend import next_meal as nm, meal_micronutrients as micro, diet_patterns
    from backend.catalog_reference import REFERENCE_ID_BASE
    patterns = [p for p in diet_patterns.library()["patterns"] if p["recommendation_mode"] == "meal_filter"]
    return dict(
        equipment=nm.EQUIPMENT, allergens=nm.ALLERGENS, synonyms=nm.SYNONYMS,
        referenceBase=REFERENCE_ID_BASE,
        labels={f"{label}({unit})": value for _, _, label, unit, value in micro.NUTRIENTS},
        recipes={str(d["id"]): dict(
            keys=sorted(d["keys"]), category=d["category"], snack=d["category"] == "中式点心",
            ingredients=[sorted(raw["keys"]) for raw in d["ingredients"]],
            patterns={p["id"]: diet_patterns.recipe_focus(p, d) for p in patterns if diet_patterns.recipe_focus(p, d)}
        ) for d in nm._recipes()})


def catalog(folder):
    data = export(folder)
    from backend import next_meal as nm, meal_micronutrients as micro
    out = []
    for d in nm._recipes():
        ingredients = d["ingredients"]
        info = d["allergen_info"]
        variety = [sum(group.get(field, 0) for _, _, group in micro._contributions(ingredients))
                   / (d["yieldGrams"] * .2 * reference) for _, field, _, _, reference in micro.NUTRIENTS]
        out.append(dict(**data["recipes"][str(d["id"])], id=d["id"], name=d["name"],
                        nutrients={k: d[k] for k in (*nm.NUTRIENTS, "fiber")}, yieldGrams=d["yieldGrams"],
                        cooking=d["cooking"], ingredientNames=[i["name"] for i in ingredients], variety=variety,
                        allergens=sorted(set(info["possible"] + info["contains"]))))
    return dict(recipes=out, synonyms=data["synonyms"])


if __name__ == "__main__":
    fn = catalog if "--catalog" in sys.argv else export
    args = [a for a in sys.argv[1:] if a != "--catalog"]
    print(json.dumps(fn(args[0] if args else Path(__file__).resolve().parents[2]),
                     ensure_ascii=False, separators=(",", ":")))
