# Formats engine: measured capability report

Everything below was read out of the FFmpeg build named here, and the verified column was produced by writing real files and reading them back. No format is listed as supported because a document says so.

## The build that was measured

| item | value |
| --- | --- |
| ffmpeg | `<ffmpeg>` |
| version | 8.1.3-instinct |
| generated | 2026-12-26T14:06:48+00:00 |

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

348 checks over 153 containers: 152 verified, 37 could not be written on a kind the container claims, 51 on a kind it never claimed, 15 written but not readable back, 93 excluded. Rows and containers are different counts: one container can hold several kinds of stream.

| intent | verified | written not readable | failed | excluded |
| --- | --- | --- | --- | --- |
| audio | 88 | 2 | 18 | 31 |
| video | 51 | 4 | 11 | 33 |
| subtitle | 13 | 9 | 59 | 29 |

Containers with at least one stream written and read back: 117 of 153. 6 more were written but never read back, so they count in the denominator and not in the verified number.

17 of the verified rows are headerless formats (raw PCM and the like). Their files carry no header, so the read-back named the format explicitly: those rows prove the muxer wrote bytes that decode as that raw format, not that the file identifies itself.

### Written, but this build cannot read it back

The muxer produced a file and the build's own tools then refused it. Writing works; reading does not, so an exported file of this kind could not be checked by the app itself.

| container | intent | ext | reason |
| --- | --- | --- | --- |
| a64 | video | a64 | written file does not probe: work/probe-a64-video.a64: Invalid data found when processing input |
| asf_stream | audio | asf | written file does not probe: work/probe-asf_stream-audio.asf: Invalid data found when processing input |
| asf_stream | video | asf | written file does not probe: work/probe-asf_stream-video.asf: Invalid data found when processing input |
| dvd | subtitle | dvd | written file does not decode |
| gxf | subtitle | gxf | written file has streams [] |
| mpeg | subtitle | mpg | written file does not decode |
| mpegts | subtitle | ts | written file has streams ['data'] |
| mpjpeg | video | mjpg | written file does not decode |
| rawvideo | video | rgb | written file does not probe: [rawvideo @ 0x56554ab02380] [IMGUTILS @ 0x7ffd79eeb1a0] Picture size 0x0 is invalid \| work/probe-rawvideo-video.rgb: Invalid argume |
| rawvideo | subtitle | rgb | written file does not probe: [rawvideo @ 0x55d8ef9c3380] [IMGUTILS @ 0x7ffc4cb40ae0] Picture size 0x0 is invalid \| work/probe-rawvideo-subtitle.rgb: Invalid arg |
| svcd | subtitle | vob | written file does not decode |
| ttml | subtitle | ttml | written file does not probe: work/probe-ttml-subtitle.ttml: Invalid data found when processing input |
| vcd | subtitle | vcd | written file does not decode |
| vob | subtitle | vob | written file does not decode |
| wsaud | audio | aud | written file does not decode |

### Containers that could not be written

The build refused, or produced nothing, with the parameters the engine tried. The reason is the tool's own message. A failure can mean a missing encoder in this build, or parameters this audit did not find; it does not prove the container is unusable in another build.

| container | intent | ext | reason |
| --- | --- | --- | --- |
| ac4 | audio | ac4 | [aost#0:0 @ 0x55c938ad5580] Error selecting an encoder \| Error opening output file work/probe-ac4-audio.ac4. \| Error opening output files: E |
| aea | audio | aea | [aost#0:0 @ 0x55a76e414540] Error selecting an encoder \| Error opening output file work/probe-aea-audio.aea. \| Error opening output files: E |
| amr | audio | amr | [aost#0:0 @ 0x55584a413400] Error selecting an encoder \| Error opening output file work/probe-amr-audio.amr. \| Error opening output files: E |
| amv | audio | amv | [out#0/amv @ 0x55625d25f980] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0K |
| argo_cvg | audio | cvg | [aost#0:0 @ 0x559ef99c65c0] Error selecting an encoder \| Error opening output file work/probe-argo_cvg-audio.cvg. \| Error opening output fil |
| bit | audio | bit | [aost#0:0 @ 0x55862a3de540] Error selecting an encoder \| Error opening output file work/probe-bit-audio.bit. \| Error opening output files: E |
| codec2 | audio | c2 | [aost#0:0 @ 0x556d908af540] Error selecting an encoder \| Error opening output file work/probe-codec2-audio.c2. \| Error opening output files: |
| codec2raw | audio | codec2raw | [aost#0:0 @ 0x560acabfa540] Error selecting an encoder \| Error opening output file work/probe-codec2raw-audio.codec2raw. \| Error opening out |
| daud | audio | 302 | [out#0/daud @ 0x55c562749980] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0 |
| dv | audio | dv | [out#0/dv @ 0x558bf6e15800] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0Ki |
| film_cpk | audio | cpk | [out#0/film_cpk @ 0x5617a3e8c980] Nothing was written into output file, because at least one of its streams received no packets. \| size=     |
| gsm | audio | gsm | [aost#0:0 @ 0x563723ee9540] Error selecting an encoder \| Error opening output file work/probe-gsm-audio.gsm. \| Error opening output files: E |
| iamf | audio | iamf | [opus @ 0x55e3d2c8a200] Average Intensity Stereo band: 20.0 \| [opus @ 0x55e3d2c8a200] Dual Stereo used: -nan% \| Conversion failed! |
| ilbc | audio | lbc | [aost#0:0 @ 0x563691441400] Error selecting an encoder \| Error opening output file work/probe-ilbc-audio.lbc. \| Error opening output files:  |
| lc3 | audio | lc3 | [aost#0:0 @ 0x561283dc1400] Error selecting an encoder \| Error opening output file work/probe-lc3-audio.lc3. \| Error opening output files: E |
| mxf | audio | mxf | [out#0/mxf @ 0x55c03d7d4800] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0K |
| mxf_d10 | audio | bin | [out#0/mxf_d10 @ 0x555ddd2af800] Nothing was written into output file, because at least one of its streams received no packets. \| size=      |
| oma | audio | oma | [aost#0:0 @ 0x55c02e992540] Error selecting an encoder \| Error opening output file work/probe-oma-audio.oma. \| Error opening output files: E |
| jacosub | subtitle | js | [sost#0:0 @ 0x55ab8de52480] Error selecting an encoder \| Error opening output file work/probe-jacosub-subtitle.js. \| Error opening output fi |
| mcc | subtitle | mcc | [sost#0:0 @ 0x55ac87e1b540] Error selecting an encoder \| Error opening output file work/probe-mcc-subtitle.mcc. \| Error opening output files |
| microdvd | subtitle | sub | [sost#0:0 @ 0x55807f0cd480] Error selecting an encoder \| Error opening output file work/probe-microdvd-subtitle.sub. \| Error opening output  |
| mxf | subtitle | mxf | [sost#0:0 @ 0x55abd70e7700] Error selecting an encoder \| Error opening output file work/probe-mxf-subtitle.mxf. \| Error opening output files |
| mxf_opatom | subtitle | mxf | [sost#0:0 @ 0x55c1fb08d700] Error selecting an encoder \| Error opening output file work/probe-mxf_opatom-subtitle.mxf. \| Error opening outpu |
| rcwt | subtitle | rcwt | [sost#0:0 @ 0x5603e00fd300] Error selecting an encoder \| Error opening output file work/probe-rcwt-subtitle.rcwt. \| Error opening output fil |
| scc | subtitle | scc | [sost#0:0 @ 0x560cdb0054c0] Error selecting an encoder \| Error opening output file work/probe-scc-subtitle.scc. \| Error opening output files |
| sup | subtitle | sup | [sost#0:0 @ 0x55657cedb480] Error selecting an encoder \| Error opening output file work/probe-sup-subtitle.sup. \| Error opening output files |
| amv | video | amv | [out#0/amv @ 0x55b447140a40] Nothing was written into output file, because at least one of its streams received no packets. \| frame=    0 fp |
| apv | video | apv | [vost#0:0 @ 0x5620f6b18680] Error selecting an encoder \| Error opening output file work/probe-apv-video.apv. \| Error opening output files: E |
| avs2 | video | avs | [vost#0:0 @ 0x55a2a8cb0680] Error selecting an encoder \| Error opening output file work/probe-avs2-video.avs. \| Error opening output files:  |
| avs3 | video | avs3 | [vost#0:0 @ 0x55c8600ba680] Error selecting an encoder \| Error opening output file work/probe-avs3-video.avs3. \| Error opening output files: |
| cavsvideo | video | cavs | [vost#0:0 @ 0x557a994e5680] Error selecting an encoder \| Error opening output file work/probe-cavsvideo-video.cavs. \| Error opening output f |
| evc | video | evc | [vost#0:0 @ 0x5610965ac680] Error selecting an encoder \| Error opening output file work/probe-evc-video.evc. \| Error opening output files: E |
| filmstrip | video | flm | [out#0/filmstrip @ 0x55af92a34a40] Nothing was written into output file, because at least one of its streams received no packets. \| frame=   |
| mxf_d10 | video | bin | [out#0/mxf_d10 @ 0x562535286c00] video:33KiB audio:0KiB subtitle:0KiB other streams:0KiB global headers:0KiB muxing overhead: unknown \| fram |
| vc1 | video | vc1 | [vost#0:0 @ 0x563c461b5680] Error selecting an encoder \| Error opening output file work/probe-vc1-video.vc1. \| Error opening output files: E |
| vc1test | video | rcv | [vost#0:0 @ 0x55d6668b5740] Error selecting an encoder \| Error opening output file work/probe-vc1test-video.rcv. \| Error opening output file |
| vvc | video | 266 | [vost#0:0 @ 0x5560b3b54680] Error selecting an encoder \| Error opening output file work/probe-vvc-video.266. \| Error opening output files: E |

51 more failures were on kinds the container never claimed to take (for example a subtitle track in an audio container). They are recorded, and they are the reason plan refuses those targets, but they are not a fault in the build.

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
| psp | measured as verified, but writes nothing at the target path, so no conversion through the entry point can reach it |
| roq | the container's duration field is not the duration of its audio (an intact 10 s file reports 5.05 s), so a truncated file cannot be told from a complete one by either the tail or the decode; it is not published as verified when it cannot be shown to be complete |
| rtp | network endpoint |
| rtp_mpegts | network endpoint |
| rtsp | network endpoint |
| sap | network announce |
| segment | segmenter, writes a tree of files |
| smjpeg | declared video codec is a cover image, not a video stream |
| smoothstreaming | network playlist |
| stream_segment | segmenter, writes a tree of files |
| streamhash | checksum sink, not a media file |
| swf | the container's duration field is not the duration of its audio (an intact 10 s file reports 10.61 s and a 60% cut reports 6.36 s), so a truncated file cannot be told from a complete one; it is not published as verified when it cannot be shown to be complete |
| tee | fan-out to other outputs |
| uncodedframecrc | checksum sink, not a media file |
| webm_chunk | chunked stream output |
| webm_dash_manifest | stream manifest |
| whip | network ingest endpoint |

Extensions with a file this engine wrote and read back: 115. For the 17 headerless rows the read-back named the format, so those extensions prove the muxer wrote bytes, not that the file identifies itself.

## What this lets the app claim

- **Reading: 320 declared file extensions** (225 named by a demuxer, 95 named only by the matching muxer). At runtime the engine probes the actual file, so a file whose extension is missing from the list still opens when its content is recognised - the extension list is a fast check, not the gate.
- **Writing: 205 declared extensions, 115 of them proven** by writing a file and reading it back in this build.
- **"300 formats" is defensible as a reading claim and not as a writing claim.** The number that can be stood behind for writing is 115 extensions, or 117 containers if the claim is about containers rather than extensions.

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
