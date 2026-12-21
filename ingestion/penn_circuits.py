"""
Decode a New York Penn Station signal track circuit into the public platform track.

getVehicleData reports every running NJ Transit train's current signalling track
circuit in ICS_TRACK_CKT (e.g. "JO-AJO13ATK", "AA-A180TK"). At NY Penn those
circuits belong to Amtrak's A and JO interlockings, and their names encode the
platform track the train set is standing on -- typically ~20-30 minutes before
departure, while NJ Transit's own board posts the track only ~10 minutes ahead.
This is the signal the accurate third-party NY Penn tools use; historical
"this train usually gets track N" guessing is right only ~9-16% of the time.

The rule (interlocking numbering runs opposite to the public signs):

    platform = 22 - n

where n is the number after "AJO" in "JO-AJO13ATK" / "JO-AJO16TK", or the two
digits after "-A" in "AA-A180TK". Only circuits ending in "TK" are track
circuits; route/points indications ("...R", "...N", ...) decode to nothing,
except "AA-145R", which is where a set standing on platform 1 is reported.

Credit: the rule was worked out and published by dknowles2/ha-njtransit
(Apache-2.0, custom_components/njtransit/api/circuits.py), and confirmed
independently by another NY Penn tracker (e.g. AA-A180TK -> 4, JO-AJO16TK -> 6). This is a
fresh implementation of that published rule, not a copy of either project's code.
OnTrack measures its own hit rate against posted tracks
(ml/compute_track_predictions.py -> track_method_accuracy), so if Amtrak ever
renames circuits, the measured accuracy will show it rather than hide it.
"""
from __future__ import annotations

import re

NY_PENN_PLATFORMS = range(1, 22)

_AJO = re.compile(r"AJO(\d+)[AB]?TK$")
_A_SERIES = re.compile(r"-A(\d\d)\dTK$")
_EXCEPTIONS = {"AA-145R": "1"}
# Only Penn's own interlockings: "A" (AA-...) and "JO" (JO-...). The same suffix
# shapes could exist at another interlocking, which must decode to nothing.
_PENN_PREFIXES = ("AA-", "JO-")


def decode_ny_penn_track(circuit: str | None) -> str | None:
    """Public NY Penn platform track for a circuit name, or None when the circuit
    isn't a NY Penn platform track circuit (unknown is honest; a guess is not)."""
    if not circuit:
        return None
    name = circuit.strip().upper()
    if name in _EXCEPTIONS:
        return _EXCEPTIONS[name]
    if not name.startswith(_PENN_PREFIXES):
        return None
    match = _AJO.search(name) or _A_SERIES.search(name)
    if not match:
        return None
    track = 22 - int(match.group(1))
    return str(track) if track in NY_PENN_PLATFORMS else None
