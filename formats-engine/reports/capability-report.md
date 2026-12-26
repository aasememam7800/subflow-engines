# Formats engine: measured capability report

Everything below was read out of the FFmpeg build named here, and the verified column was produced by writing real files and reading them back. No format is listed as supported because a document says so.

## The build that was measured

| item | value |
| --- | --- |
| ffmpeg | `/opt/instinct/media/bin/ffmpeg` |
| version | 8.1.3-instinct |
| generated | 2026-12-26T02:53:18+00:00 |

Libraries enabled in this build that matter for media: libaom, libass, libdav1d, libfreetype, libfribidi, libharfbuzz, libmp3lame, libopus, libvorbis, libvpx, libwebp, libx264, libx265.

## What the build declares

| measure | count |
| --- | --- |
| demuxers (read) | 360 |
| muxers (write) | 182 |
| formats that both read and write | 134 |
| file extensions it declares readable | 320 |
| file extensions it declares writable | 205 |
| extensions both readable and writable | 188 |
| audio decoders | 222 |
| audio encoders | 77 |
| video decoders | 272 |
| video encoders | 99 |
| subtitle decoders | 22 |
| subtitle encoders | 11 |

## What the engine verified by writing and reading back

281 attempts across 148 containers: 142 verified, 44 could not be written, 7 written but not readable back, 88 excluded.

| intent | verified | written not readable | failed | excluded |
| --- | --- | --- | --- | --- |
| audio | 85 | 2 | 24 | 28 |
| video | 51 | 4 | 12 | 32 |
| subtitle | 6 | 1 | 8 | 28 |

At least one stream written and read back: 115 of 148 containers attempted.

### Written, but this build cannot read it back

The muxer produced a file and the build's own tools then refused it. Writing works; reading does not, so an exported file of this kind could not be checked by the app itself.

| container | intent | ext | reason |
| --- | --- | --- | --- |
| a64 | video | a64 | written file does not probe: work/probe-a64-video.a64: Invalid data found when processing input |
| asf_stream | audio | asf | written file does not probe: work/probe-asf_stream-audio.asf: Invalid data found when processing input |
| asf_stream | video | asf | written file does not probe: work/probe-asf_stream-video.asf: Invalid data found when processing input |
| mpjpeg | video | mjpg | written file does not decode |
| rawvideo | video | yuv | written file does not probe: [rawvideo @ 0x55b59faa9380] [IMGUTILS @ 0x7ffd1369d850] Picture size 0x0 is invalid \| work/probe-rawvideo-video.yuv: Invalid argume |
| ttml | subtitle | ttml | written file does not probe: work/probe-ttml-subtitle.ttml: Invalid data found when processing input |
| wsaud | audio | aud | written file does not decode |

### Containers that could not be written

The build refused, or produced nothing, with the parameters the engine tried. The reason is the tool's own message. A failure can mean a missing encoder in this build, or parameters this audit did not find; it does not prove the container is unusable in another build.

| container | intent | ext | reason |
| --- | --- | --- | --- |
| ac4 | audio | ac4 | [aost#0:0 @ 0x564ea59ad940] Error selecting an encoder \| Error opening output file work/probe-ac4-audio.ac4. \| Error opening output files: Encoder not found |
| aea | audio | aea | [aost#0:0 @ 0x562ccf7308c0] Error selecting an encoder \| Error opening output file work/probe-aea-audio.aea. \| Error opening output files: Encoder not found |
| alp | audio | tun | [out#0/alp @ 0x5582c947cd00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bitrate= |
| amr | audio | amr | [aost#0:0 @ 0x55e8ef8b5900] Error selecting an encoder \| Error opening output file work/probe-amr-audio.amr. \| Error opening output files: Encoder not found |
| amv | audio | amv | [out#0/amv @ 0x560fbd485d00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bitrate= |
| argo_cvg | audio | cvg | [aost#0:0 @ 0x564b53895980] Error selecting an encoder \| Error opening output file work/probe-argo_cvg-audio.cvg. \| Error opening output files: Encoder not foun |
| bit | audio | bit | [aost#0:0 @ 0x55f54e63c8c0] Error selecting an encoder \| Error opening output file work/probe-bit-audio.bit. \| Error opening output files: Encoder not found |
| codec2 | audio | c2 | [aost#0:0 @ 0x55ec4bd378c0] Error selecting an encoder \| Error opening output file work/probe-codec2-audio.c2. \| Error opening output files: Encoder not found |
| codec2raw | audio | codec2raw | [aost#0:0 @ 0x5602c23a08c0] Error selecting an encoder \| Error opening output file work/probe-codec2raw-audio.codec2raw. \| Error opening output files: Encoder n |
| daud | audio | 302 | [out#0/daud @ 0x559defa54d00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bitrate |
| dts | audio | dts | [out#0/dts @ 0x55a5bd7f1d00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bitrate= |
| dv | audio | dv | [out#0/dv @ 0x55df7e995d00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bitrate=N |
| film_cpk | audio | cpk | [out#0/film_cpk @ 0x55899b200d00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bit |
| gsm | audio | gsm | [aost#0:0 @ 0x55aa82ac28c0] Error selecting an encoder \| Error opening output file work/probe-gsm-audio.gsm. \| Error opening output files: Encoder not found |
| gxf | audio | gxf | [out#0/gxf @ 0x556e20885d00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bitrate= |
| iamf | audio | iamf | [opus @ 0x55766a9be740] Average Intensity Stereo band: 20.0 \| [opus @ 0x55766a9be740] Dual Stereo used: -nan% \| Conversion failed! |
| ilbc | audio | lbc | [aost#0:0 @ 0x55955fe09900] Error selecting an encoder \| Error opening output file work/probe-ilbc-audio.lbc. \| Error opening output files: Encoder not found |
| lc3 | audio | lc3 | [aost#0:0 @ 0x561dfe266900] Error selecting an encoder \| Error opening output file work/probe-lc3-audio.lc3. \| Error opening output files: Encoder not found |
| mxf | audio | mxf | [out#0/mxf @ 0x561297994d00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bitrate= |
| mxf_d10 | audio | bin | [out#0/mxf_d10 @ 0x55e45e92ed00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bitr |
| mxf_opatom | audio | mxf | [out#0/mxf_opatom @ 0x558ebebbfd00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A b |
| oma | audio | oma | [aost#0:0 @ 0x55bf99d2f8c0] Error selecting an encoder \| Error opening output file work/probe-oma-audio.oma. \| Error opening output files: Encoder not found |
| psp | audio | mp4 | size=       0KiB time=N/A bitrate=N/A speed=N/A elapsed=0:00:00.00     \| [aac @ 0x55664f68c640] Qavg: nan \| Conversion failed! |
| roq | audio | roq | [out#0/roq @ 0x56022493fd00] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0KiB time=N/A bitrate= |
| jacosub | subtitle | jss | [sost#0:0 @ 0x55acd09bfa00] Error selecting an encoder \| Error opening output file work/probe-jacosub-subtitle.jss. \| Error opening output files: Encoder not fo |
| mcc | subtitle | mcc | [sost#0:0 @ 0x55e7c61b1ac0] Error selecting an encoder \| Error opening output file work/probe-mcc-subtitle.mcc. \| Error opening output files: Encoder not found |
| microdvd | subtitle | sub | [sost#0:0 @ 0x56162438da00] Error selecting an encoder \| Error opening output file work/probe-microdvd-subtitle.sub. \| Error opening output files: Encoder not f |
| mxf | subtitle | mxf | [sost#0:1 @ 0x55a64f916e80] Error selecting an encoder \| Error opening output file work/probe-mxf-subtitle.mxf. \| Error opening output files: Encoder not found |
| mxf_opatom | subtitle | mxf | [sost#0:1 @ 0x562022e0a900] Error selecting an encoder \| Error opening output file work/probe-mxf_opatom-subtitle.mxf. \| Error opening output files: Encoder not |
| rcwt | subtitle | rcwt | [sost#0:0 @ 0x55f936ab36c0] Error selecting an encoder \| Error opening output file work/probe-rcwt-subtitle.rcwt. \| Error opening output files: Encoder not foun |
| scc | subtitle | scc | [sost#0:0 @ 0x55980a17eac0] Error selecting an encoder \| Error opening output file work/probe-scc-subtitle.scc. \| Error opening output files: Encoder not found |
| sup | subtitle | sup | [sost#0:0 @ 0x55964e8d6a00] Error selecting an encoder \| Error opening output file work/probe-sup-subtitle.sup. \| Error opening output files: Encoder not found |
| amv | video | amv | [out#0/amv @ 0x55dc807ff100] Nothing was written into output file, because at least one of its streams received no packets. \| frame=    0 fps=0.0 q=0.0 Lsize=   |
| apv | video | apv | [vost#0:0 @ 0x5649f81df800] Error selecting an encoder \| Error opening output file work/probe-apv-video.apv. \| Error opening output files: Encoder not found |
| avs2 | video | avs | [vost#0:0 @ 0x557544b05800] Error selecting an encoder \| Error opening output file work/probe-avs2-video.avs. \| Error opening output files: Encoder not found |
| avs3 | video | avs3 | [vost#0:0 @ 0x558e3f557800] Error selecting an encoder \| Error opening output file work/probe-avs3-video.avs3. \| Error opening output files: Encoder not found |
| cavsvideo | video | cavs | [vost#0:0 @ 0x557f9be94800] Error selecting an encoder \| Error opening output file work/probe-cavsvideo-video.cavs. \| Error opening output files: Encoder not fo |
| evc | video | evc | [vost#0:0 @ 0x5569ff595800] Error selecting an encoder \| Error opening output file work/probe-evc-video.evc. \| Error opening output files: Encoder not found |
| filmstrip | video | flm | [out#0/filmstrip @ 0x55ff8f4acc40] Nothing was written into output file, because at least one of its streams received no packets. \| frame=    0 fps=0.0 q=0.0 Ls |
| ico | video | png | [out#0/ico @ 0x5620ccd10c40] Nothing was written into output file, because at least one of its streams received no packets. \| frame=    0 fps=0.0 q=0.0 Lsize=   |
| mxf_d10 | video | bin | [out#0/mxf_d10 @ 0x5602c43b1cc0] video:33KiB audio:13KiB subtitle:0KiB other streams:0KiB global headers:0KiB muxing overhead: unknown \| frame=    1 fps=0.0 q=2 |
| vc1 | video | vc1 | [vost#0:0 @ 0x5634f219e800] Error selecting an encoder \| Error opening output file work/probe-vc1-video.vc1. \| Error opening output files: Encoder not found |
| vc1test | video | rcv | [vost#0:0 @ 0x55d9f9a5c8c0] Error selecting an encoder \| Error opening output file work/probe-vc1test-video.rcv. \| Error opening output files: Encoder not found |
| vvc | video | vvc | [vost#0:0 @ 0x5653e1de6800] Error selecting an encoder \| Error opening output file work/probe-vvc-video.vvc. \| Error opening output files: Encoder not found |

### Excluded on purpose

Not attempted, with the reason. Network endpoints, pipes, checksum sinks and segmenters cannot be proven by writing one local file; an audio container whose declared video codec is cover art was not given a video stream.

| container | reason |
| --- | --- |
| aiff | declared video codec is a cover image, not a video stream |
| crc | checksum sink, not a media file |
| dash | network playlist, needs a segment tree and a server path |
| data | raw data sink |
| ffmetadata | metadata file, not a media container |
| fifo | named pipe |
| flac | declared video codec is a cover image, not a video stream |
| framecrc | checksum sink, not a media file |
| framehash | checksum sink, not a media file |
| framemd5 | checksum sink, not a media file |
| hash | checksum sink, not a media file |
| hds | network playlist |
| hls | network playlist, needs a segment tree and a server path |
| image2pipe | pipe output |
| md5 | checksum sink, not a media file |
| mkvtimestamp_v2 | timestamp text file, not a media container |
| mp3 | declared video codec is a cover image, not a video stream |
| null | discards the output, so nothing can be read back |
| rtp | network endpoint |
| rtp_mpegts | network endpoint |
| rtsp | network endpoint |
| sap | network announce |
| segment | segmenter, writes a tree of files |
| smjpeg | declared video codec is a cover image, not a video stream |
| smoothstreaming | network playlist |
| stream_segment | segmenter, writes a tree of files |
| streamhash | checksum sink, not a media file |
| tee | fan-out to other outputs |
| uncodedframecrc | checksum sink, not a media file |
| webm_chunk | chunked stream output |
| webm_dash_manifest | stream manifest |
| whip | network ingest endpoint |

Extensions proven by a file this engine wrote and read back: 107.

## What this lets the app claim

- **Reading: 320 declared file extensions.** That is the build's own list. At runtime the engine probes the actual file, so a file whose extension is missing from the list still opens when its content is recognised - the extension list is a fast check, not the gate.
- **Writing: 205 declared extensions, 107 of them proven** by writing a file and reading it back in this build.
- **"300 formats" is defensible as a reading claim and not as a writing claim.** The number that can be stood behind for writing is 107 extensions, or 115 containers if the claim is about containers rather than extensions.

## What this does not cover

- **A different FFmpeg build.** The table belongs to the binary above. The Windows build the app ships is a different binary: run the same commands there and its own table is produced.
- **Hardware encoders** (NVENC, QSV, AMF). They are absent from this build and are a runtime property of the machine, not of the format.
- **Encrypted or DRM media**, and anything a demuxer rejects by content even when the extension looks familiar.
- **Quality and speed.** This engine says whether a conversion is possible, not how good or how fast it is.
- **Subtitle-only containers carrying video tracks** are tested; subtitle styling, fonts and burn-in are not part of this piece.

## Reproducing it

```
python3 -m formats_engine.cli catalog
python3 -m formats_engine.cli audit --shard 0/8   # repeat 1/8 .. 7/8
python3 -m formats_engine.cli merge-audit data/audit-part-*.json
python3 -m formats_engine.cli report
python3 -m unittest discover -s tests -v
```
