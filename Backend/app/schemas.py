import logging
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.dietary import DietaryFilters, dietary_tags
from app.taste import TasteProfile

logger = logging.getLogger(__name__)
logger.debug("Schemas module loaded")

# Fixed list so the browse filter doesn't split "Italian" / "italian" / "Italian-American".
CUISINES = (
    "American",
    "Chinese",
    "French",
    "Greek",
    "Indian",
    "Italian",
    "Japanese",
    "Korean",
    "Mediterranean",
    "Mexican",
    "Middle Eastern",
    "Thai",
    "Other",
)
_CUISINE_LOOKUP = {c.lower(): c for c in CUISINES}


def normalize_cuisine(value: Any) -> str | None:
    """Map to a canonical cuisine; unknown labels become "Other" rather than failing."""
    if not isinstance(value, str) or not value.strip():
        return None
    return _CUISINE_LOOKUP.get(value.strip().lower(), "Other")


class RecipeCreate(BaseModel):
    name: str
    servings: str | None = None
    time: str | None = None
    calories: str | None = None
    cuisine: str | None = None

    ingredients: list[dict[str, Any]]
    instructions: list[dict[str, Any]]

    notes: str | None = None
    image_url: str | None = None

    @field_validator("cuisine", mode="before")
    @classmethod
    def _normalize_cuisine(cls, value):
        return normalize_cuisine(value)


class GeneratedIngredient(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True, str_strip_whitespace=True)

    name: str = Field(min_length=1)
    quantity: str | None = None


class GeneratedInstructionSection(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    section: str | None = None
    steps: list[str] = Field(min_length=1)


class GeneratedRecipe(RecipeCreate):
    """LLM output contract: the fields the frontend reads must have the right shape."""

    # The model often returns numbers here (e.g. "servings": 4); the DB stores strings.
    model_config = ConfigDict(coerce_numbers_to_str=True, str_strip_whitespace=True)

    name: str = Field(min_length=1)
    ingredients: list[GeneratedIngredient] = Field(min_length=1)
    instructions: list[GeneratedInstructionSection] = Field(min_length=1)


class GeneratedSubstitutes(BaseModel):
    """LLM output contract for ingredient swaps."""

    substitutes: list[str] = Field(min_length=1)

    @field_validator("substitutes")
    @classmethod
    def _clean(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            value = value.strip()
            if value and value.lower() not in {c.lower() for c in cleaned}:
                cleaned.append(value)
        if not cleaned:
            raise ValueError("no usable substitutes")
        return cleaned[:3]


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=6, ge=1, le=20)
    filters: DietaryFilters = DietaryFilters()


class SubstitutionResponse(BaseModel):
    ingredient: str
    substitutes: list[str]
    source: str  # "dict", "cache" or "ai"


class CuisineCount(BaseModel):
    cuisine: str
    count: int


class RecipeResponse(RecipeCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int

    @computed_field
    @property
    def dietary_tags(self) -> list[str]:
        return sorted(dietary_tags(self.ingredients))


class AssistantResponse(BaseModel):
    source: str
    results: list[RecipeResponse]


class SearchHit(BaseModel):
    score: float  # reciprocal-rank-fusion score, higher is better
    recipe: RecipeResponse


class SearchResponse(BaseModel):
    query: str
    results: list[SearchHit]


class CravingRecipeRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    filters: DietaryFilters = DietaryFilters()
    profile: TasteProfile = TasteProfile()


class RecipeRef(BaseModel):
    id: int
    name: str


class CravingRecipeResponse(BaseModel):
    recipe: RecipeResponse
    inspired_by: list[RecipeRef]


class RefineRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=300)

    @field_validator("instruction")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("instruction must not be blank")
        return value


class RefineResponse(BaseModel):
    recipe: RecipeResponse
    refined_from: RecipeRef


class PlannedNewDish(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    replace_day: int | None = None
    name: str = Field(min_length=1)
    ingredients: list[str] = Field(min_length=1)


class MealPlanDraft(BaseModel):
    """LLM output contract for the meal planner: one of the offered options, maybe one new dish."""

    option: int = Field(ge=1)
    new_dish: PlannedNewDish | None = None


MAX_PLAN_DAYS = 7


class MealPlanRequest(BaseModel):
    ingredients: list[str] = Field(min_length=1, max_length=40)
    days: int = Field(default=3, ge=1, le=MAX_PLAN_DAYS)
    filters: DietaryFilters = DietaryFilters()
    profile: TasteProfile = TasteProfile()


class MealPlanDay(BaseModel):
    day: int
    recipe: RecipeResponse
    new: bool  # generated for this plan rather than picked from stored recipes
    uses_pantry: list[str]


class ShoppingItem(BaseModel):
    name: str
    quantities: list[str]
    days: list[int]


class PantryUse(BaseModel):
    ingredient: str
    days: list[int]


class MealPlanResponse(BaseModel):
    days: list[MealPlanDay]
    shopping_list: list[ShoppingItem]
    staples: list[str]
    pantry_used: list[PantryUse]
    pantry_unused: list[str]
    steps: list[str]  # what the planner did, in order


class PhotoIngredientsRequest(BaseModel):
    # Base64 JPEG/PNG, or a data URL; ~5 MB once decoded (checked in app.photo).
    image: str = Field(min_length=1, max_length=7_000_000)


class DetectedIngredients(BaseModel):
    """LLM output contract for photo extraction; an empty list is a valid answer."""

    ingredients: list[str]


class PhotoIngredientsResponse(BaseModel):
    ingredients: list[str]


class LeftoversRequest(BaseModel):
    leftovers: str = Field(min_length=1, max_length=500)
    filters: DietaryFilters = DietaryFilters()
    profile: TasteProfile = TasteProfile()


class LeftoverItem(BaseModel):
    text: str  # as typed: "half a roast chicken"
    name: str  # the food, for matching: "chicken"


class LeftoversResponse(BaseModel):
    recipe: RecipeResponse
    leftovers: list[LeftoverItem]
    # Ingredients beyond the leftovers and pantry staples.
    to_buy: list[str]


class PantryItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    expires: date | None = None


class UseItUpRequest(BaseModel):
    items: list[PantryItemIn] = Field(min_length=1, max_length=200)
    # The cook's local date, so "expires tomorrow" doesn't depend on the server's timezone.
    today: date
    filters: DietaryFilters = DietaryFilters()
    limit: int = Field(default=9, ge=1, le=30)


class ExpiringUse(BaseModel):
    name: str
    days_left: int


class UseItUpResult(BaseModel):
    recipe: RecipeResponse
    uses_expiring: list[ExpiringUse]
    uses: list[str]
    to_buy: list[str]


class UseItUpResponse(BaseModel):
    results: list[UseItUpResult]
    # Pantry items expiring within a week, soonest first, so the UI can offer to generate around them.
    expiring: list[ExpiringUse]
    # Past their date: never suggested, listed so the UI can say why.
    expired: list[str]


class ShoppingListRequest(BaseModel):
    have: list[str] = []


class ShoppingListResponse(BaseModel):
    need: list[dict[str, Any]]
    have: list[dict[str, Any]]
    staples: list[dict[str, Any]]
