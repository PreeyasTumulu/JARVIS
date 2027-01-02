"""How much one unit is in another: "10 km in miles", "180 pounds in kilos" (ADR-193).

The numbers never change, so nothing is looked up and it works without the internet. Cups, pints,
and gallons are the American ones, which the answer says for gallons and pints.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jarvis.tools.base import Risk, Sensitivity, ToolContext, ToolError, ToolResult
from jarvis.tools.data.spoken import number
from jarvis.tools.registry import tool


@dataclass(frozen=True)
class Unit:
    kind: str
    one: str
    many: str
    size: float  # in the smallest or the usual unit of its kind
    zero: float = 0.0  # where its scale begins, for temperatures


_TABLE: tuple[tuple[str, str, str, float, str], ...] = (
    # kind, one, many, size, and what else it is called
    ("length", "millimeter", "millimeters", 0.001, "mm"),
    ("length", "centimeter", "centimeters", 0.01, "cm cms"),
    ("length", "meter", "meters", 1, "m mtr mtrs"),
    ("length", "kilometer", "kilometers", 1000, "km kms k.m. kilo_meter kilo_meters"),
    ("length", "inch", "inches", 0.0254, "in"),
    ("length", "foot", "feet", 0.3048, "ft"),
    ("length", "yard", "yards", 0.9144, "yd yds"),
    ("length", "mile", "miles", 1609.344, "mi"),
    ("length", "nautical mile", "nautical miles", 1852, "nmi"),
    ("weight", "milligram", "milligrams", 0.001, "mg"),
    ("weight", "gram", "grams", 1, "g gm gms gr"),
    ("weight", "kilogram", "kilograms", 1000, "kg kgs kilo kilos"),
    ("weight", "tonne", "tonnes", 1_000_000, "ton tons metric_ton metric_tons"),
    ("weight", "ounce", "ounces", 28.349523125, "oz"),
    ("weight", "pound", "pounds", 453.59237, "lb lbs"),
    ("weight", "stone", "stone", 6350.29318, "stones"),
    ("weight", "tola", "tolas", 11.6638038, ""),
    ("weight", "quintal", "quintals", 100_000, ""),
    ("volume", "milliliter", "milliliters", 0.001, "ml mls"),
    ("volume", "liter", "liters", 1, "l ltr ltrs"),
    ("volume", "teaspoon", "teaspoons", 0.00492892159375, "tsp"),
    ("volume", "tablespoon", "tablespoons", 0.01478676478125, "tbsp"),
    ("volume", "cup", "cups", 0.2365882365, ""),
    ("volume", "fluid ounce", "fluid ounces", 0.0295735295625, "fl_oz"),
    ("volume", "American pint", "American pints", 0.473176473, "pint pints us_pint us_pints"),
    ("volume", "quart", "quarts", 0.946352946, ""),
    ("volume", "American gallon", "American gallons", 3.785411784,
     "gallon gallons us_gallon us_gallons"),
    ("area", "square centimeter", "square centimeters", 0.0001, "sq_cm"),
    ("area", "square meter", "square meters", 1, "sq_m sqm square_metres"),
    ("area", "square kilometer", "square kilometers", 1_000_000, "sq_km"),
    ("area", "square inch", "square inches", 0.00064516, "sq_in"),
    ("area", "square foot", "square feet", 0.09290304, "sq_ft sqft sq_feet square_foots"),
    ("area", "square yard", "square yards", 0.83612736, "sq_yd sq_yards gaj"),
    ("area", "square mile", "square miles", 2_589_988.110336, "sq_mi sq_miles"),
    ("area", "acre", "acres", 4046.8564224, ""),
    ("area", "hectare", "hectares", 10_000, "ha"),
    ("area", "cent", "cents", 40.468564224, ""),
    ("area", "gunta", "guntas", 101.17141056, "guntha gunthas"),
    ("speed", "kilometer per hour", "kilometers per hour", 1000 / 3600,
     "kmph kph km/h km/hr kmh kms_per_hour km_per_hour kilometers_an_hour kilometres_an_hour"),
    ("speed", "mile per hour", "miles per hour", 1609.344 / 3600, "mph miles_an_hour"),
    ("speed", "meter per second", "meters per second", 1, "m/s mps"),
    ("speed", "knot", "knots", 1852 / 3600, ""),
    ("time", "second", "seconds", 1, "sec secs"),
    ("time", "minute", "minutes", 60, "min mins"),
    ("time", "hour", "hours", 3600, "hr hrs"),
    ("time", "day", "days", 86_400, ""),
    ("time", "week", "weeks", 604_800, ""),
    ("time", "year", "years", 365 * 86_400, ""),
    ("data", "megabyte", "megabytes", 1e6, "mb mbs"),
    ("data", "kilobyte", "kilobytes", 1e3, "kb kbs"),
    ("data", "gigabyte", "gigabytes", 1e9, "gb gbs gig gigs"),
    ("data", "terabyte", "terabytes", 1e12, "tb tbs"),
    ("energy", "calorie", "calories", 4184, "kcal kilocalorie kilocalories"),
    ("energy", "kilojoule", "kilojoules", 1000, "kj"),
    ("energy", "kilowatt hour", "kilowatt hours", 3_600_000, "kwh"),
    ("power", "watt", "watts", 1, "w"),
    ("power", "kilowatt", "kilowatts", 1000, "kw"),
    ("power", "horsepower", "horsepower", 745.69987158227, "hp bhp"),
)  # fmt: skip
_HEAT = (
    (Unit("heat", "degree Celsius", "degrees Celsius", 1), "celsius centigrade c celcius"),
    (Unit("heat", "degree Fahrenheit", "degrees Fahrenheit", 5 / 9, -32 * 5 / 9),
     "fahrenheit f farenheit fahrenheits"),
    (Unit("heat", "kelvin", "kelvin", 1, -273.15), "kelvin k"),
)  # fmt: skip


def _names() -> dict[str, Unit]:
    names: dict[str, Unit] = {}
    for kind, one, many, size, others in _TABLE:
        unit = Unit(kind, one, many, size)
        for name in (one, many, *(other.replace("_", " ") for other in others.split())):
            names[name.casefold()] = unit
            names[name.casefold().replace("meter", "metre").replace("liter", "litre")] = unit
    for unit, others in _HEAT:
        names.update(dict.fromkeys((unit.one.casefold(), unit.many.casefold()), unit))
        names.update(dict.fromkeys(others.split(), unit))
    return names


_UNITS = _names()
# One letter, or a word with other meanings: only as the unit next to a number.
SHORT = frozenset({"m", "g", "l", "c", "f", "k", "w", "in", "gr", "cent", "cents", "ha", "stone"})


def unit_of(text: str) -> Unit | None:
    """The unit these words are, or None."""
    words = " ".join(text.casefold().replace("\u00b0", "degrees ").replace(".", "").split())
    words = re.sub(r"^(?:the|an?) ", "", words)
    found = _UNITS.get(words)
    if found is None:  # "degrees fahrenheit", "degree c"
        bare = re.sub(r"^degrees? ", "", words)
        found = _UNITS.get(bare) if bare != words else None
        found = found if found is not None and found.kind == "heat" else None
    return found


def converted(amount: float, one: Unit, other: Unit) -> float:
    return (amount * one.size + one.zero - other.zero) / other.size


def _said(value: float, unit: Unit) -> str:
    text = number(value)
    return f"{text} {unit.one if text == '1' else unit.many}"


def _height(value: float, unit: Unit) -> str:
    """Nobody is 5.58 feet tall: ", about 5 feet 7 inches"."""
    inches = round(value * 12)
    if unit.one != "foot" or not 12 < inches < 120 or inches % 12 == 0:
        return ""
    feet, rest = divmod(inches, 12)
    small = f"{rest} inch{'' if rest == 1 else 'es'}"
    return f", about {feet} {'foot' if feet == 1 else 'feet'} {small}"


@tool(risk=Risk.SAFE, sensitivity=Sensitivity.PUBLIC, timeout_s=5)
async def convert_units(
    ctx: ToolContext, amount: float, from_unit: str, to_unit: str
) -> ToolResult:
    """Convert a length, weight, volume, area, speed, time, temperature, or file size, for "10 km
    in miles" or "350 fahrenheit in celsius". For money use convert_currency.

    Args:
        amount: How many, for example 10.
        from_unit: The unit it is in, for example "km".
        to_unit: The unit wanted, for example "miles".
    """
    one, other = unit_of(from_unit), unit_of(to_unit)
    for unit, name in ((one, from_unit), (other, to_unit)):
        if unit is None:
            raise ToolError(f"I don't know the unit '{name}'.")
    assert one is not None
    assert other is not None
    if one.kind != other.kind:
        raise ToolError(f"{one.many} and {other.many} measure different things.")
    value = converted(amount, one, other)
    speech = f"{_said(amount, one)} is {_said(value, other)}{_height(value, other)}."
    if {one.one, other.one} == {"gigabyte", "megabyte"} and amount == 1:
        speech = speech[:-1] + ", and Windows counts 1,024 of them." if value > 1 else speech
    return ToolResult.success(
        data={"amount": amount, "from": one.many, "value": value, "to": other.many}, speech=speech
    )
