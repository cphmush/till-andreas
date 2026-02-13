How to run it:
python als_tempo_scan.py "/path/to/2021/projects" --target-bpm 115 --tolerance 0.02
or
python3 als_tempo_scan.py "/path/to/2021/projects" --target-bpm 115 --tolerance 0.02

Write a CSV (more relevant than above):
python als_tempo_scan.py "/path/to/2021/projects" --csv ableton_2021_tempos.csv
or
python3 als_tempo_scan.py "/path/to/2021/projects" --csv ableton_2021_tempos.csv

Show parsing errors (handy when some .als are weird):
python als_tempo_scan.py "/path/to/2021/projects" --show-errors
or
python3 als_tempo_scan.py "/path/to/2021/projects" --show-errors

python3 is usually what you use on mac...
