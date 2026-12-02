"""Naming rules ported from the unified backend (Claude Bugs 3, 4, 5).

Multi-word entities keep every word, Python keywords get a trailing
underscore, plurals are real English, and slugs round-trip.
"""
import pytest

from app.naming import camel, pascal, plural_slug, singular_slug, slugify


@pytest.mark.parametrize("name,expected", [
    ("Meal Plan", "meal_plan"),
    ("Grocery List", "grocery_list"),
    ("Class", "class_"),
    ("Recipe", "recipe"),
    ("User", "user"),
    ("Activity / Entry", "activity_entry"),  # "/" -> underscore
])
def test_slugify(name, expected):
    assert slugify(name) == expected


@pytest.mark.parametrize("slug,expected", [
    ("meal_plan", "meal_plans"),
    ("class_", "classes"),
    ("recipe", "recipes"),
    ("entry", "entries"),
    ("activity", "activities"),
    ("meal-plans", "meal_plans"),  # hyphens normalised, then pluralised
])
def test_plural_slug(slug, expected):
    assert plural_slug(slug) == expected


@pytest.mark.parametrize("plural,expected", [
    ("classes", "class_"),
    ("entries", "entry"),
    ("activities", "activity"),
    ("meal_plans", "meal_plan"),
    ("meal-plans", "meal_plan"),
    ("recipes", "recipe"),
])
def test_singular_slug(plural, expected):
    assert singular_slug(plural) == expected


def test_pascal_keeps_keyword_underscore():
    assert pascal("meal_plan") == "MealPlan"
    assert pascal("class_") == "Class_"


def test_camel_segments():
    assert camel("meal-plans") == "MealPlans"
    assert camel("class") == "Class"


def test_slug_round_trips():
    for entity in ("User", "Recipe", "Meal Plan", "Grocery List", "Class"):
        slug = slugify(entity)
        assert singular_slug(plural_slug(slug)) == slug, entity
