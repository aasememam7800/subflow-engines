"""tts_engine - voices and subtitle synchronisation, standalone."""
from .dub import VERSION, DubOptions, dub_file
from .models import Cue, SynthResult, Voice, WordTiming
from .sync import CuePlan, SyncOptions, plan_placement, retimed_cues

__all__ = ["VERSION", "DubOptions", "dub_file", "Cue", "SynthResult", "Voice", "WordTiming",
           "CuePlan", "SyncOptions", "plan_placement", "retimed_cues"]
__version__ = VERSION
