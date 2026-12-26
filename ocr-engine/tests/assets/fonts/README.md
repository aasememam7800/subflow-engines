# The test fonts

These travel with the tests so that a test which draws text resolves its font from the
package rather than from the machine it runs on. A font taken from the system makes
the suite's result a statement about the system: the Windows runner failed fourteen
tests with PIL's "cannot open resource", because two modules hardcoded a Linux path
and the rest resolved through a helper whose remaining candidates were system paths.

- `DejaVuSans.ttf` covers Latin, Greek and Cyrillic; it is what the Latin-script tests
  draw with.
- `NotoSansArabic-Regular.ttf` is what an Arabic drawing test uses.
- `LICENCE-DejaVu.txt` and `LICENCE-NotoSansArabic.txt` are the licence texts, copied
  from the distributions the fonts came from. Both permit redistribution and
  modification; neither font is modified here. `THIRD_PARTY_NOTICES.md` names both.

Arabic and the CJK scripts also exist as corpus pages rendered by the corpus builder;
a test that needs a CJK font at run time skips by name rather than failing inside a
drawing call. Nothing here is part of the engine: the shipped archive carries neither
these files nor any other font.
