"""tts_engine - voices and subtitle synchronisation, standalone.

The stable boundary for the application is tts_engine.api: DubRequest,
DubResult and dub(). Everything else is internal.
"""
from .api import API_VERSION, DubRequest, DubResult, LanguageOutput, dub, dub_async
from .dub import VERSION, DubOptions, dub_file
from .models import Cue, SynthResult, Voice, WordTiming
from .sync import CuePlan, SyncOptions, plan_placement, retimed_cues
from .targets import Target, VoiceLanguageError

__all__ = ["VERSION", "API_VERSION", "DubRequest", "DubResult", "LanguageOutput", "dub",
           "dub_async", "DubOptions", "dub_file", "Cue", "SynthResult", "Voice", "WordTiming",
           "CuePlan", "SyncOptions", "plan_placement", "retimed_cues", "Target",
           "VoiceLanguageError"]
__version__ = VERSION
