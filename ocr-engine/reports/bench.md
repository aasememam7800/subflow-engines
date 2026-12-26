# OCR engine accuracy

- Engine: ocr-engine 0.1.0, tesseract 4.1.1, models from /workspace/ocr-engine/tessdata
- Language mode: `auto`
- Images: 80 in 88.4s (2154 ms/image)

## By condition

| condition | n | CER mean | CER max | WER mean | conf |
| --- | --- | --- | --- | --- | --- |
| blurred | 10 | 0.007 | 0.067 | 0.007 | 92.8 |
| clean | 10 | 0.009 | 0.067 | 0.023 | 92.1 |
| dark | 10 | 0.009 | 0.067 | 0.023 | 92.1 |
| low_contrast | 10 | 0.007 | 0.067 | 0.007 | 93.1 |
| noisy | 10 | 0.007 | 0.067 | 0.007 | 93.4 |
| outlined | 10 | 0.049 | 0.294 | 0.049 | 89.9 |
| rotated | 10 | 0.007 | 0.067 | 0.007 | 93.3 |
| small | 10 | 0.031 | 0.200 | 0.057 | 91.4 |

## By script

| script | n | CER mean | CER max | WER mean | conf |
| --- | --- | --- | --- | --- | --- |
| arabic | 24 | 0.004 | 0.024 | 0.027 | 90.7 |
| japanese | 16 | 0.026 | 0.294 | 0.026 | 91.8 |
| korean | 16 | 0.046 | 0.200 | 0.046 | 90.2 |
| latin | 24 | 0.000 | 0.000 | 0.000 | 95.6 |

## Worst five

| image | CER | reference | hypothesis |
| --- | --- | --- | --- |
| japanese_0_outlined.png | 0.294 | これは画面に表示されたテキストです | ごごれは画面に表示されだ元キストす |
| korean_1_small.png | 0.200 | 회의는 목요일 오전 아홉 시 반입니다 | 회의는 목요일 오전 OFS 시반입 니다 |
| korean_0_outlined.png | 0.067 | 이것은 화면에 표시된 텍스트입니다 | 이것은 와면에 표시된 텍스트 입니다 |
| korean_1_clean.png | 0.067 | 회의는 목요일 오전 아홉 시 반입니다 | 회의는 목요일 오전 아홈시반입 니다 |
| korean_1_dark.png | 0.067 | 회의는 목요일 오전 아홉 시 반입니다 | 회의는 목요일 오전 아홈시반입 니다 |
