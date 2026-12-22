from fli.models import Airport, FlightSegment, TripType

def build_flight_segments(
    origin: Airport, destination: Airport | list[Airport], departure_date: str, return_date: str | None = None
) -> tuple[list[FlightSegment], TripType]: ...
