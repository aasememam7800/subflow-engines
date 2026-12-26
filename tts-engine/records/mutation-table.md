# Mutation table

One mutation per claim, each naming the test that must go red. Every entry was
run from a fresh extraction of the archive, with `__pycache__` cleared and
`PYTHONDONTWRITEBYTECODE=1`, and every restore was verified by sha256 against
`records/mutation-baseline.json` rather than against this run's own copy.
`size same` marks an entry whose byte count did not change - the case where
cached bytecode could hide a mutation. Reproduce with
`python3 tools/mutation_check.py`; it refuses to run on a tree that does not
match the baseline.

| id | claim | file | expected | observed | bytes before -> after | size same |
| --- | --- | --- | --- | --- | --- | --- |
| M01 | the lock asks whether the process is RUNNING, not whether a handle opens | `tts_engine/dub.py` | red | **red** - AssertionError: assert True is False | 49168 -> 49152 | no |
| M02 | ERROR_INVALID_PARAMETER means gone, not cannot-be-told | `tts_engine/dub.py` | red | **red** - AssertionError: assert None is False | 49168 -> 49110 | no |
| M03 | a pid reused by a later process is not the lock's holder | `tts_engine/dub.py` | red | **red** - AssertionError: assert False is True | 49168 -> 49102 | no |
| M04 | an access denial is reported at once, a sharing violation is retried | `tts_engine/state.py` | red | **red** - AssertionError: [Errno 13] Access is denied | 12775 -> 12734 | no |
| M05 | the memory call is found under either export, and named when neither exists | `tts_engine/mem.py` | red | **red** - RuntimeError: mem_unavailable: neither psapi.GetProcessMemoryInfo nor kernel32.K32GetProcessMemoryInfo is available, so peak memory cannot be measured on this machine | 6549 -> 6510 | no |
| M06 | the memory reading is kilobytes, not bytes | `tts_engine/mem.py` | red | **red** - assert 524288 == 512 | 6549 -> 6541 | no |
| M18 | the Windows measurement returns what it measured | `tts_engine/mem.py` | red | **red** - assert 0 == 524288 | 6549 -> 6510 | no |
| M07 | subtitle bytes do not depend on the platform's line ending | `tts_engine/dub.py` | gap | **GAP** - cannot go red on Linux: text mode only translates a newline on Windows, so removing newline="\n" changes nothing here. The Windows run is the proof, and the byte assertion is the same test that proved it on r4b. | 49168 -> 49154 | no |
| M08 | a progress stage the tuple does not name is refused by name | `tts_engine/dub.py` | red | **red** - Failed: DID NOT RAISE ValueError | 49168 -> 49145 | no |
| M09 | the clip cost is published per second of speech, not per cue only | `tts_engine/contract.py` | red | **red** - AssertionError: assert 'KB' == 'KB<path>' | 101458 -> 101456 | no |
| M10 | each unit carries exactly the keys the manifest declares | `tts_engine/contract.py` | red | **red** - KeyError: 'with_clips_mb_per_minute' | 101458 -> 101455 | no |
| M11 | the published tolerance is the exact half of the published range | `tts_engine/contract.py` | red | **red** - AssertionError: {'value': 27.5, 'unit': 'ms per audio second', 'basis': 'policy', 'measured_at': '2026-12-26', ...} | 101458 -> 101458 | YES |
| M12 | every inline word timing is checked against its own cue | `tts_engine/verify.py` | red | **red** - AssertionError: [] | 25270 -> 25255 | no |
| M13 | the verifier re-fingerprints a delivered video's audio | `tts_engine/verify.py` | red | **red** - AssertionError: a video carrying the original audio verified clean | 25270 -> 25254 | no |
| M14 | the subtitle timeline is a second reference for the track's length | `tts_engine/verify.py` | red | **red** - AssertionError: {'ok': True, 'detail': 'track 7122 ms, last subtitle cue ends 7260 ms', 'checks': ['track_reaches_last_cue']} | 25270 -> 25233 | no |
| M15 | the return figure says it is the maximum of its cases | `tts_engine/contract.py` | red | **red** - AssertionError: slowest of 10 trials per case, measured from the cancel being visible to the run returning; (in_flight_request_ms and external_tool_step_ms), so when the external tool is the slower case this number and external_tool_step_ms | 101458 -> 101408 | no |
| M16 | the published-files figure has one name, at the contract's level | `tts_engine/contract.py` | red | **red** - AssertionError: the figure is published twice | 101458 -> 101454 | no |
| M17 | an unreadable store is reported on every run, not only runs that write | `tts_engine/contract.py` | red | **red** - AssertionError: [] | 101458 -> 101346 | no |
| M19 | the pseudo-handle is declared pointer-sized before the call | `tts_engine/mem.py` | red | **red** - AssertionError: assert None is <class 'ctypes.c_void_p'> | 6549 -> 6492 | no |
| M20 | the memory call declares its argument types | `tts_engine/mem.py` | red | **red** - AssertionError: None | 6549 -> 6469 | no |
| M21 | a budget has a floor: zero is no measurement, not a small one | `tts_engine/mem.py` | red | **red** - AssertionError: peak RSS 0 kB is not a plausible measurement | 6549 -> 6505 | no |
| M22 | the allowlist refuses a shell script outside tools/ - a claim about the shipped policy the packer calls, not about the archive; M23 is the mutation that proves the packer applies it | `tools/archive_policy.py` | red | **red** - AssertionError: assert not True | 7641 -> 7621 | no |
| M23 | the packer refuses a script from a directory the tests skip | `tools/archive_policy.py` | red | **red** - AssertionError: the packer accepted a tree holding .cache<path> (exit 0); the policy did not refuse it: | 7641 -> 7640 | no |
| M24 | the memory measurement is about this process, not its parent | `tts_engine/mem.py` | red | **red** - AssertionError: the child could not measure a peak belonging to this process: | 6549 -> 6346 | no |
| M25 | the shipped mutation record names no path of this machine, so the build
                      value still recomputes from a fresh extraction | `tools/mutation_check.py` | red | **red** - AssertionError: the writer puts this machine's path back the next time the table runs | 31169 -> 31157 | no |
| M26 | the build identity is sorted by path, not by digest, so a consumer recomputes the value the package names | `tts_engine/contract.py` | red | **red** - AssertionError: assert '0263829989b6...25c7  a.txt\n' == '87428fc52280...3f  b<path>\n' | 101458 -> 101452 | no |
| M27 | the manifest declares every file the build counts, and only those | `tts_engine/contract.py` | red | **red** - AssertionError: the shipped manifest declares a different set from the code | 101458 -> 101463 | no |
| M28 | no shipped file carries the retired engine display name | `tts_engine/cli.py` | red | **red** - AssertionError: the CLI still shows the retired display name | 10239 -> 10204 | no |
| M29 | a shipped record carries no run time | `tts_engine/contract.py` | red | **red** - AssertionError: the code still stamps a run time into the record | 101458 -> 101481 | no |
| M30 | the build names the declared set, not the directory it sits in | `tts_engine/contract.py` | red | **red** - AssertionError: a stray file moved the build: the identity is naming the directory rather than the declared set | 101458 -> 101653 | no |
| M31 | an explicit TTS_FFMPEG beats an ambient PATH | `tts_engine/audio.py` | red | **red** - AssertionError: assert '<path>' == '<path>' | 12995 -> 13079 | no |
| M32 | a finding names its path in one spelling, whatever the platform | `tools/archive_policy.py` | red | **red** - AssertionError: [('.cache\\evil.sh', 'lives under .cache/, a directory that never ships'), ('.cache\\evil.sh', 'lives under .cache/, a directory that never ships')] | 7641 -> 7656 | no |
| M33 | the baseline comparison answers the same for both separators | `tools/archive_policy.py` | red | **red** - AssertionError: assert ['tts_engine\... not shipped'] == [] | 7641 -> 7627 | no |
| M34 | a file prefix that cannot be a file name is refused | `tts_engine/dub.py` | red | **red** - Failed: DID NOT RAISE ValueError | 49168 -> 49134 | no |
| M35 | a Windows device name is not accepted as a file prefix | `tts_engine/dub.py` | red | **red** - Failed: DID NOT RAISE ValueError | 49168 -> 49150 | no |
| M36 | the manifest write retries a sharing violation | `tts_engine/contract.py` | red | **red** - PermissionError: [Errno 32] The process cannot access the file | 101458 -> 101417 | no |
| M37 | no text-mode open() in the package omits its encoding | `tests/test_languages.py` | red | **red** - AssertionError: [('tests<path>', 114)] | 5930 -> 5912 | no |
| M38 | a shipped record carries no path of the machine that wrote it | `tools/record_claims.py` | red | **red** - AssertionError: ["records<path>: no 'archive sha256' line", "records<path>: no 'build' line"] | 7806 -> 7801 | no |
| M39 | a gap in the machine-readable list is named in the prose | `tools/record_claims.py` | red | **red** - AssertionError: ["records<path>: no 'archive sha256' line"] | 7806 -> 7781 | no |
| M40 | the live answer keeps the shape and meaning of the offline one | `tts_engine/contract.py` | red | **red** - AssertionError: the proven set changed with the probe | 101458 -> 101638 | no |
| M41 | a record naming a foreign build while claiming this contract is refused | `tools/record_claims.py` | red | **red** - AssertionError: ('a foreign build claiming this contract', 'names a build this package is not', ["records<path>: claims this package's contract and build but does not say the archive it names is not the one carrying it"]) | 7806 -> 7791 | no |
| M42 | a record must carry a build line | `tools/record_claims.py` | red | **red** - AssertionError: ['records<path>: an absolute path in a shipped record (<path>)', "records<path>: no 'archive sha256' line"] | 7806 -> 7744 | no |
| M43 | the archive hash is anchored to its labelled line and to its file name | `tools/record_claims.py` | red | **red** - AssertionError: ('an archive sha256 no file name carries', 'not the one its file name carries', []) | 7806 -> 7762 | no |
| M44 | this tree's build cannot be pasted into a record about another build | `tools/record_claims.py` | red | **red** - AssertionError: ('a build named for another contract', 'while stating another contract', ["records<path>: claims this package's contract and build but does not say the archive it names is not the one carrying it"]) | 7806 -> 7794 | no |
| M45 | a record claiming this package says whose archive it names | `tools/record_claims.py` | red | **red** - AssertionError: ("this package's contract and build, without saying whose archive it names", 'not the one carrying it', []) | 7806 -> 7761 | no |
| M46 | the refusal does not also claim there is no limit | `tts_engine/contract.py` | red | **red** - AssertionError: {'limits.max_minutes': 'not-enforced'} | 101458 -> 101494 | no |
| M47 | a cancelled run does not call a file it never read verified | `tts_engine/contract.py` | red | **red** - AssertionError: {'kind': 'audio', 'path': '<path>', 'size_bytes': 0, 'format': 'mp3', ...} | 101458 -> 101457 | no |
| M48 | the publish path retries a sharing violation | `tts_engine/dub.py` | red | **red** - PermissionError: [Errno 32] The process cannot access the file | 49168 -> 49124 | no |
| C00 | inert control: a comment inside the same function changes nothing | `tts_engine/dub.py` | green | **green** - passed | 49168 -> 49223 | no |

**49 entries: 47 red, 1 declared gap, 1 control green**
