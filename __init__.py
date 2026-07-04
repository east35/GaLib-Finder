"""GaLib-Finder — optional acquisition plugin for GaLib.

Mounted as ``finder/`` inside a GaLib checkout. GaLib imports ``client`` from
this package and calls ``matches`` / ``download_series`` on it. The Weeb Central
scraper itself lives in ``weebcentral.py``; this module only exposes the client
contract so the GaLib core stays source-agnostic.
"""
try:
    from . import weebcentral  # mounted as the `finder/` package inside GaLib
except ImportError:
    import weebcentral  # repo root on sys.path (standalone / tests)


class _Client:
    def matches(self, url: str) -> bool:
        """True if this finder knows how to download the given URL."""
        return "weebcentral.com" in url and "/series/" in url

    def download_series(self, url, output, *, chapters=None, log=print, stop=None):
        """Download a series and return its directory Path."""
        return weebcentral.download_series(
            url, output, chapters=chapters, log=log, stop=stop
        )


client = _Client()
