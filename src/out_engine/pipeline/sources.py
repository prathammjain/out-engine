"""Registry of the Cricsheet datasets the pipeline knows how to fetch.

The initial subset is deliberately small: men's T20 internationals and men's ODIs.
World Cup matches are contained in these archives and are identified by event name.
"""

from dataclasses import dataclass

CRICSHEET_BASE = "https://cricsheet.org"
PEOPLE_REGISTER_URL = f"{CRICSHEET_BASE}/register/people.csv"
# Alternative names per person (e.g. "Virat Kohli" for "V Kohli"), used for search.
NAMES_REGISTER_URL = f"{CRICSHEET_BASE}/register/names.csv"


@dataclass(frozen=True)
class Dataset:
    key: str
    url: str
    description: str
    match_type: str  # Cricsheet info.match_type value we accept from this archive


DATASETS: dict[str, Dataset] = {
    "t20i_male": Dataset(
        key="t20i_male",
        url=f"{CRICSHEET_BASE}/downloads/t20s_male_json.zip",
        description="Men's T20 internationals (all), Cricsheet JSON",
        match_type="T20",
    ),
    "odi_male": Dataset(
        key="odi_male",
        url=f"{CRICSHEET_BASE}/downloads/odis_male_json.zip",
        description="Men's One Day Internationals (all), Cricsheet JSON",
        match_type="ODI",
    ),
}
