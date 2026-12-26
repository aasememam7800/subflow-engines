# OCR engine accuracy

- Engine: ocr-engine 0.1.0, tesseract 4.1.1, models from /workspace/ocr-engine/tessdata
- Language mode: `per-script`
- Images: 80 in 16.9s (411 ms/image)

## By condition

| condition | n | CER mean | CER max | WER mean | conf |
| --- | --- | --- | --- | --- | --- |
| clean | 20 | 0.005 | 0.067 | 0.012 | 93.4 |
| dark | 20 | 0.005 | 0.067 | 0.012 | 93.4 |
| outlined | 20 | 0.037 | 0.294 | 0.037 | 91.2 |
| small | 20 | 0.006 | 0.067 | 0.019 | 93.2 |

## By script

| script | n | CER mean | CER max | WER mean | conf |
| --- | --- | --- | --- | --- | --- |
| arabic | 12 | 0.008 | 0.024 | 0.054 | 89.1 |
| chinese | 8 | 0.031 | 0.250 | 0.031 | 88.6 |
| french | 8 | 0.000 | 0.000 | 0.000 | 95.7 |
| german | 8 | 0.000 | 0.000 | 0.000 | 95.8 |
| japanese | 8 | 0.045 | 0.294 | 0.045 | 89.1 |
| korean | 8 | 0.042 | 0.067 | 0.042 | 90.5 |
| latin | 12 | 0.000 | 0.000 | 0.000 | 95.4 |
| spanish | 8 | 0.000 | 0.000 | 0.000 | 95.4 |
| turkish | 8 | 0.000 | 0.000 | 0.000 | 95.8 |

## Worst five

| image | CER | reference | hypothesis |
| --- | --- | --- | --- |
| japanese_0_outlined.png | 0.294 | これは画面に表示されたテキストです | ごごれは画面に表示されだ元キストす |
| chinese_1_outlined.png | 0.250 | 会议改到星期四上午九点半。 | 会 议 改 到 星期 四 上 年 九 总 半 s |
| korean_0_outlined.png | 0.067 | 이것은 화면에 표시된 텍스트입니다 | 이것은 와면에 표시된 텍스트 입니다 |
| korean_1_clean.png | 0.067 | 회의는 목요일 오전 아홉 시 반입니다 | 회의는 목요일 오전 아홈시반입 니다 |
| korean_1_dark.png | 0.067 | 회의는 목요일 오전 아홉 시 반입니다 | 회의는 목요일 오전 아홈시반입 니다 |
