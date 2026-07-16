"""DSD-FME capture plugin -- placeholder.

RadioScribe doesn't yet know DSD-FME's real per-call filename convention (no
sample recordings have been verified against it, unlike SDRTrunkPlugin which
was built and confirmed against 645 real recordings). Guessing at a format
here risks the same class of silent-mis-parse bug that SDRTrunk's patched
talkgroups caused before that was fixed against real files.

To implement this for real: gather sample filenames from an actual DSD-FME
setup (plus whatever wrapper script does the per-call splitting, since
DSD-FME itself is just a decoder), then write `parse_filename` following the
pattern in plugins/sdrtrunk.py.
"""

from .base import CapturePlugin, ParsedCall


class DSDFMEPlugin(CapturePlugin):
    name = "dsd-fme"
    file_glob = "*.wav"  # placeholder -- confirm against real DSD-FME output
    implemented = False

    def parse_filename(self, name: str) -> ParsedCall | None:
        raise NotImplementedError(
            "The dsd-fme plugin is a placeholder -- RadioScribe doesn't yet know "
            "DSD-FME's real per-call filename convention. See plugins/dsdfme.py "
            "for how to implement this once real sample filenames are available."
        )
