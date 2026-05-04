# Bambu Lab Timelapse Downloader

Downloads timelapse videos from a Bambu Lab printer over implicit FTPS. No external dependencies — Python 3 stdlib only.

## Credits
This is a port/adaptation from https://github.com/Yury-MonZon/timelapse_downloader
Adaptation done by Opus 4.6

## Setup

Create `config.json` next to the script:

```json
{
    "printer_ip": "192.168.1.100",
    "access_code": "your_access_code"
}
```

The access code is found in the printer's LCD under Network > Access Code (or in Bambu Studio).

## Usage

```
python get_timelapse.py              # download latest
python get_timelapse.py --all        # download all
python get_timelapse.py --list       # list available timelapses
python get_timelapse.py --all --delete   # download all, then delete from printer
python get_timelapse.py --out ~/Videos   # custom output directory
```

Files are saved to `./timelapse/` by default.
