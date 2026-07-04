# GaLib-Finder

Optional acquisition plugin for [GaLib](https://github.com/east35/GaLib). It
scrapes and downloads manga series from [Weeb Central](https://weebcentral.com)
into GaLib's library folder as `.cbz` archives with `ComicInfo.xml` metadata,
a `details.json`, and a cover.

GaLib's reader/library work without this plugin; installing it turns on the
download half. Keeping the finder separate lets the GaLib core stay
source-agnostic.

## The `client` contract

GaLib mounts this repo as the `finder/` package and imports a single `client`
object from it:

```python
# finder/__init__.py  (this repo)
class _Client:
    def matches(self, url: str) -> bool: ...        # owns the weebcentral.com/series/ check
    def download_series(self, url, output, *, chapters=None, log=print, stop=None) -> Path: ...

client = _Client()
```

- `matches(url)` — whether this finder recognizes the URL.
- `download_series(url, output, *, chapters=None, log=print, stop=None)` —
  downloads the series into `output`, calling `log(str)` per progress line and
  polling `stop() -> bool` for cancellation. Returns the series directory `Path`.

When the plugin is absent, GaLib's download endpoints return 503 and the UI
hides the download affordances.

## Install

From a GaLib checkout:

```sh
git submodule add https://github.com/east35/GaLib-Finder.git finder
git submodule update --init finder
docker compose up -d --build
```

## Development

```sh
pip install -r requirements.txt
python -m pytest
```

The unit tests exercise the offline parsing helpers (`parse_series_url`,
`parse_range`, `chapter_parts`) and `client.matches`; the live network path is
not exercised by the suite.

## License

AGPL-3.0.
