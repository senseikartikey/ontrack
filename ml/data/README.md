# Seed data

## `seed_codebook.json`

A NY Penn Station track codebook from a third-party NY Penn tracker (built
2026-09-14 from ~180k logged RailData readings), vendored unchanged and used
with the author's permission. It maps NJ Transit board-row GPS coordinates
(`gps`) and `getVehicleData` signal circuits (`circuits`) to the platform track
that was eventually posted, keeping only entries that pointed to one track at
least 95% of the time. Ask before reusing it anywhere else.

`compute_track_predictions.py` uses it only as a starting point. Once OnTrack's
own data has at least 5 departures for a coordinate or circuit, that data
decides: an entry that stops matching posted tracks is dropped, not trusted
forever.
