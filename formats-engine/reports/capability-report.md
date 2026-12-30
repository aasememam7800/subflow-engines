# Formats engine: measured capability report

Everything below was read out of the FFmpeg build named here, and the verified column was produced by writing real files and reading them back. No format is listed as supported because a document says so.

## The build that was measured

| item | value |
| --- | --- |
| ffmpeg | `<ffmpeg>` |
| version | 9.1-essentials_build-www.gyan.dev |
| generated | 2026-12-29T16:18:11+00:00 |

Libraries enabled in this build that matter for media: libaom, libass, libfreetype, libfribidi, libharfbuzz, libmp3lame, libopus, libvorbis, libvpx, libwebp, libx264, libx265.

## What the build declares

| measure | count |
| --- | --- |
| demuxers (read) | 369 |
| muxers (write) | 187 |
| formats that both read and write | 135 |
| file extensions it declares readable | 364 |
| file extensions it declares writable | 208 |
| extensions both readable and writable | 191 |
| audio decoders | 229 |
| audio encoders | 86 |
| video decoders | 295 |
| video encoders | 125 |
| subtitle decoders | 22 |
| subtitle encoders | 11 |

## What the engine verified by writing and reading back

358 checks over 158 containers: 154 verified, 39 could not be written on a kind the container claims, 56 on a kind it never claimed, 16 written but not readable back, 93 excluded. Rows and containers are different counts: one container can hold several kinds of stream.

| intent | verified | written not readable | failed | excluded |
| --- | --- | --- | --- | --- |
| audio | 90 | 2 | 16 | 31 |
| video | 51 | 5 | 15 | 33 |
| subtitle | 13 | 9 | 64 | 29 |

Containers with at least one stream written and read back: 119 of 158. 7 more were written but never read back, so they count in the denominator and not in the verified number.

17 of the verified rows are headerless formats (raw PCM and the like). Their files carry no header, so the read-back named the format explicitly: those rows prove the muxer wrote bytes that decode as that raw format, not that the file identifies itself.

### Written, but this build cannot read it back

The muxer produced a file and the build's own tools then refused it. Writing works; reading does not, so an exported file of this kind could not be checked by the app itself.

| container | intent | ext | reason |
| --- | --- | --- | --- |
| a64 | video | a64 | written file does not probe: work\probe-a64-video.a64: Invalid data found when processing input |
| asf_stream | audio | asf | written file does not probe: work\probe-asf_stream-audio.asf: Invalid data found when processing input |
| asf_stream | video | asf | written file does not probe: work\probe-asf_stream-video.asf: Invalid data found when processing input |
| dvd | subtitle | dvd | written file does not decode |
| gxf | subtitle | gxf | written file has streams [] |
| iterm2 | video | iterm2 | written file does not probe: work\probe-iterm2-video.iterm2: Invalid data found when processing input |
| mpeg | subtitle | mpg | written file does not decode |
| mpegts | subtitle | ts | written file has streams ['data'] |
| mpjpeg | video | mjpg | written file does not decode |
| rawvideo | video | rgb | written file does not probe: [rawvideo @ 00000228b62f8500] [IMGUTILS @ 000000f15b5fef10] Picture size 0x0 is invalid \| work\probe-rawvideo-video.rgb: Invalid ar |
| rawvideo | subtitle | rgb | written file does not probe: [rawvideo @ 0000017749ec7700] [IMGUTILS @ 0000002e71fff690] Picture size 0x0 is invalid \| work\probe-rawvideo-subtitle.rgb: Invalid |
| svcd | subtitle | vob | written file does not decode |
| ttml | subtitle | ttml | written file does not probe: work\probe-ttml-subtitle.ttml: Invalid data found when processing input |
| vcd | subtitle | vcd | written file does not decode |
| vob | subtitle | vob | written file does not decode |
| wsaud | audio | aud | written file does not decode |

### Containers that could not be written

The build refused, or produced nothing, with the parameters the engine tried. The reason is the tool's own message. A failure can mean a missing encoder in this build, or parameters this audit did not find; it does not prove the container is unusable in another build.

| container | intent | ext | reason |
| --- | --- | --- | --- |
| ac4 | audio | ac4 | [aost#0:0 @ 00000225ee656ac0] Error selecting an encoder \| Error opening output file work\probe-ac4-audio.ac4. \| Error opening output files: |
| aea | audio | aea | [aost#0:0 @ 0000016b2e738b40] Error selecting an encoder \| Error opening output file work\probe-aea-audio.aea. \| Error opening output files: |
| amv | audio | amv | [out#0/amv @ 00000218bff05980] Nothing was written into output file, because at least one of its streams received no packets. \| size=        |
| argo_cvg | audio | cvg | [aost#0:0 @ 00000290f8dbd400] Error selecting an encoder \| Error opening output file work\probe-argo_cvg-audio.cvg. \| Error opening output f |
| bit | audio | bit | [aost#0:0 @ 0000016884a08600] Error selecting an encoder \| Error opening output file work\probe-bit-audio.bit. \| Error opening output files: |
| codec2 | audio | c2 | [aost#0:0 @ 00000240feb788c0] Error selecting an encoder \| Error opening output file work\probe-codec2-audio.c2. \| Error opening output file |
| codec2raw | audio | codec2raw | [aost#0:0 @ 0000021a6dabadc0] Error selecting an encoder \| Error opening output file work\probe-codec2raw-audio.codec2raw. \| Error opening o |
| daud | audio | 302 | [out#0/daud @ 000001a6cecb6280] Nothing was written into output file, because at least one of its streams received no packets. \| size=       |
| dv | audio | dv | [out#0/dv @ 00000287e8784780] Nothing was written into output file, because at least one of its streams received no packets. \| size=       0 |
| film_cpk | audio | cpk | [out#0/film_cpk @ 0000027706d14ac0] Nothing was written into output file, because at least one of its streams received no packets. \| size=   |
| iamf | audio | iamf | [opus @ 000001e1c6cfb900] Average Intensity Stereo band: 20.0 \| [opus @ 000001e1c6cfb900] Dual Stereo used: nan% \| Conversion failed! |
| ilbc | audio | lbc | [aost#0:0 @ 0000013ea944cfc0] Error selecting an encoder \| Error opening output file work\probe-ilbc-audio.lbc. \| Error opening output files |
| lc3 | audio | lc3 | [aost#0:0 @ 000001a4b62ac680] Error selecting an encoder \| Error opening output file work\probe-lc3-audio.lc3. \| Error opening output files: |
| mxf | audio | mxf | [out#0/mxf @ 00000248b53d7ac0] Nothing was written into output file, because at least one of its streams received no packets. \| size=        |
| mxf_d10 | audio | bin | [out#0/mxf_d10 @ 00000245a48875c0] Nothing was written into output file, because at least one of its streams received no packets. \| size=    |
| oma | audio | oma | [aost#0:0 @ 0000017aef407a80] Error selecting an encoder \| Error opening output file work\probe-oma-audio.oma. \| Error opening output files: |
| jacosub | subtitle | js | [sost#0:0 @ 0000013a3ea938c0] Error selecting an encoder \| Error opening output file work\probe-jacosub-subtitle.js. \| Error opening output  |
| mcc | subtitle | mcc | [sost#0:0 @ 000001e2c73b1480] Error selecting an encoder \| Error opening output file work\probe-mcc-subtitle.mcc. \| Error opening output fil |
| microdvd | subtitle | sub | [sost#0:0 @ 000001515f4f3980] Error selecting an encoder \| Error opening output file work\probe-microdvd-subtitle.sub. \| Error opening outpu |
| mxf | subtitle | mxf | [sost#0:0 @ 0000015ac3795800] Error selecting an encoder \| Error opening output file work\probe-mxf-subtitle.mxf. \| Error opening output fil |
| mxf_opatom | subtitle | mxf | [sost#0:0 @ 0000020d35d618c0] Error selecting an encoder \| Error opening output file work\probe-mxf_opatom-subtitle.mxf. \| Error opening out |
| rcwt | subtitle | rcwt | [sost#0:0 @ 000001df6c671f00] Error selecting an encoder \| Error opening output file work\probe-rcwt-subtitle.rcwt. \| Error opening output f |
| scc | subtitle | scc | [sost#0:0 @ 000001a20e363b40] Error selecting an encoder \| Error opening output file work\probe-scc-subtitle.scc. \| Error opening output fil |
| sup | subtitle | sup | [sost#0:0 @ 000001844e812e00] Error selecting an encoder \| Error opening output file work\probe-sup-subtitle.sup. \| Error opening output fil |
| amv | video | amv | [out#0/amv @ 000001c7322c5440] Nothing was written into output file, because at least one of its streams received no packets. \| frame=    0  |
| apv | video | apv | [vost#0:0 @ 0000020748b92940] Error selecting an encoder \| Error opening output file work\probe-apv-video.apv. \| Error opening output files: |
| astc | video | astc | [vost#0:0 @ 000001e790dfa400] Error selecting an encoder \| Error opening output file work\probe-astc-video.astc. \| Error opening output file |
| avs2 | video | avs | [vost#0:0 @ 000002b54fceacc0] Error selecting an encoder \| Error opening output file work\probe-avs2-video.avs. \| Error opening output files |
| avs3 | video | avs3 | [vost#0:0 @ 000001f25952a4c0] Error selecting an encoder \| Error opening output file work\probe-avs3-video.avs3. \| Error opening output file |
| cavsvideo | video | cavs | [vost#0:0 @ 00000237ba8bae80] Error selecting an encoder \| Error opening output file work\probe-cavsvideo-video.cavs. \| Error opening output |
| evc | video | evc | [vost#0:0 @ 000001440fada4c0] Error selecting an encoder \| Error opening output file work\probe-evc-video.evc. \| Error opening output files: |
| filmstrip | video | flm | [out#0/filmstrip @ 0000025e53ce4c00] Nothing was written into output file, because at least one of its streams received no packets. \| frame= |
| jpeg_mpf | video | jpg | [out#0/jpeg_mpf @ 00000207a1434d40] video:24KiB audio:0KiB subtitle:0KiB other streams:0KiB global headers:0KiB muxing overhead: unknown \| f |
| ktx | video | ktx | [vost#0:0 @ 000001cb7d1da4c0] Error selecting an encoder \| Error opening output file work\probe-ktx-video.ktx. \| Error opening output files: |
| mxf_d10 | video | bin | [out#0/mxf_d10 @ 0000015a6ebc5700] video:32KiB audio:0KiB subtitle:0KiB other streams:0KiB global headers:0KiB muxing overhead: unknown \| fr |
| pdv | video | pdv | [out#0/pdv @ 000001c72e936e00] Nothing was written into output file, because at least one of its streams received no packets. \| frame=    0  |
| vc1 | video | vc1 | [vost#0:0 @ 000002397162a4c0] Error selecting an encoder \| Error opening output file work\probe-vc1-video.vc1. \| Error opening output files: |
| vc1test | video | rcv | [vost#0:0 @ 000001f16a82a4c0] Error selecting an encoder \| Error opening output file work\probe-vc1test-video.rcv. \| Error opening output fi |
| vvc | video | 266 | [vost#0:0 @ 0000020fdde0ae80] Error selecting an encoder \| Error opening output file work\probe-vvc-video.266. \| Error opening output files: |

56 more failures were on kinds the container never claimed to take (for example a subtitle track in an audio container). They are recorded, and they are the reason plan refuses those targets, but they are not a fault in the build.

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

Extensions with a file this engine wrote and read back: 117. For the 17 headerless rows the read-back named the format, so those extensions prove the muxer wrote bytes, not that the file identifies itself.

## What this lets the app claim

- **Reading: 364 declared file extensions** (270 named by a demuxer, 94 named only by the matching muxer). At runtime the engine probes the actual file, so a file whose extension is missing from the list still opens when its content is recognised - the extension list is a fast check, not the gate.
- **Writing: 208 declared extensions, 117 of them proven** by writing a file and reading it back in this build.
- **"300 formats" is defensible as a reading claim and not as a writing claim.** The number that can be stood behind for writing is 117 extensions, or 119 containers if the claim is about containers rather than extensions.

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
