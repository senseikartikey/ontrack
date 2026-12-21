# Seed data

## `beattheboard_codebook.json`

NY Penn Station track codebook from [jkatdare/BeatTheBoard](https://github.com/jkatdare/BeatTheBoard)
(`codebook.json`, commit `f52f046`, built 2026-09-14 from ~180k logged RailData readings).
It maps NJ Transit board-row GPS coordinates (`gps`) and `getVehicleData` signal
circuits (`circuits`) to the platform track that was eventually posted, keeping
only entries that pointed to one track at least 95% of the time.

The repository has no license file. OnTrack uses this file with the author's
personal permission (Kartikey Patel, December 2026). Per the author, credit
belongs on GitHub (this file and `compute_track_predictions.py`), not on the
website. Ask the author before reusing it anywhere else.

`compute_track_predictions.py` uses it only as a starting point. Once OnTrack's
own data has at least 5 departures for a coordinate or circuit, that data
decides: an entry that stops matching posted tracks is dropped, not trusted
forever. The file is vendored unchanged; refresh it by replacing the file.
