from dataclasses import dataclass, field


@dataclass
class Candidate:
    """A business found by a data source, before verification."""
    source: str                      # "OpenStreetMap" / "Google Places"
    source_id: str
    name: str
    hints: set = field(default_factory=set)       # normalised category hints (see classify.py)
    raw_categories: list = field(default_factory=list)  # human-readable categories, used as evidence
    phone: str = ""
    address: str = ""
    website: str = ""
    maps_link: str = ""
    city: str = ""
    pincode: str = ""
    lat: float = None
    lon: float = None
    description: str = ""
    permanently_closed: bool = False
