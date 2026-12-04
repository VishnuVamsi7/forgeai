"""Entity / identifier naming — one place, used by contract, FE, BE and
the Team Lead so they can never disagree again.

Rules (all verified by tests/test_naming_contract.py):
- Multi-word entities keep every word: "Meal Plan" -> slug "meal_plan",
  path "/meal-plans", class "MealPlan".
- Python keywords get a trailing underscore: "Class" -> slug "class_",
  class "Class_", module "routers/class_.py". A bare "class" module or
  class name is a SyntaxError (Claude Bug 3) and must never be emitted.
- Plurals are real English: classes (not "classe"), entries -> entry,
  activities -> activity, recipes -> recipe, meal_plans -> meal_plan.
- Function names are always valid JS/TS identifiers: [A-Za-z0-9_].
"""
import keyword
import re

# Words that are not resources — used as-is in function names instead of
# being pluralised ("me" -> "Mes" would be nonsense).
_NON_RESOURCES = {"me", "auth", "stats", "status"}

_KNOWN_SINGULARS = {
    "stats": "stats",
    "status": "status",
    "progress": "progress",
}


def slugify(name: str) -> str:
    """Display name -> snake_case identifier slug.

    "Meal Plan" -> "meal_plan"; "Class" -> "class_"; "Grocery List" ->
    "grocery_list". Non-alphanumerics become underscores.
    """
    s = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    s = re.sub(r"_+", "_", s) or "item"
    if s[0].isdigit():
        s = "e_" + s
    if keyword.iskeyword(s):
        s += "_"
    return s


def _plural_last(word: str) -> str:
    if word.endswith("ies"):
        return word  # already plural
    # "ss" must be checked BEFORE bare "s": "class" ends in "s" too.
    if word.endswith(("ss", "x", "z", "ch", "sh")):
        return word + "es"
    if word.endswith("s"):
        return word  # already plural
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def plural_slug(slug: str) -> str:
    """Slug -> plural slug. "meal_plan" -> "meal_plans"; "class_" -> "classes".
    Hyphens are normalised to underscores ("meal-plans" -> "meal_plans")."""
    slug = slug.replace("-", "_")
    core = slug[:-1] if slug.endswith("_") and keyword.iskeyword(slug[:-1]) else slug
    parts = core.split("_")
    parts[-1] = _plural_last(parts[-1])
    return "_".join(parts)


def singular_slug(plural: str) -> str:
    """Plural slug -> singular slug. "classes" -> "class_"; "entries" ->
    "entry"; "meal_plans" -> "meal_plan"; "meal-plans" -> "meal_plan"."""
    plural = plural.replace("-", "_")
    if plural in _KNOWN_SINGULARS:
        return plural
    parts = plural.split("_")
    last = parts[-1]
    if last.endswith("ies") and len(last) > 3:
        last = last[:-3] + "y"
    elif re.search(r"(ss|sh|ch|x|z)es$", last):
        last = last[:-2]
    elif last.endswith("s") and not last.endswith("ss"):
        last = last[:-1]
    parts[-1] = last
    out = "_".join(parts)
    if keyword.iskeyword(out):
        out += "_"
    return out


def pascal(slug: str) -> str:
    """Slug -> PascalCase class name. "meal_plan" -> "MealPlan";
    "class_" -> "Class_"."""
    suffix = "_" if slug.endswith("_") else ""
    core = slug[:-1] if suffix else slug
    return "".join(p[:1].upper() + p[1:] for p in core.split("_") if p) + suffix


def camel(segment: str) -> str:
    """One path segment -> CamelCase. "meal-plans" -> "MealPlans"."""
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[-_]", segment) if p)


def is_non_resource(segment: str) -> bool:
    return segment.lower() in _NON_RESOURCES
