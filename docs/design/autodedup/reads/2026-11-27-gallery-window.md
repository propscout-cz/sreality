# Hand-read: the merge pairs the gated gallery window adds (2026-11-27)

> Dated record. `w36` and its dial `gallery_window_photo_key` named below were never seeded; `w37` (`gallery_window_key_gate`, PROGRAM.md E1001) replaces them and keeps all 236 pairs, these 224 among them.

Read by sreality-04 for PR E1000 (`gallery_window_photo_key`). The set: every merge-zone pair of the nine-block replay under `w36` that `w34a` (w34 without `area_veto_gallery_exempt`) does not hold: 224 pairs. Facts read for each pair, from the 2026-11-25 cohort exports: source, layout, area, price, floor, total floors, order code, street, the first 150 characters of the body. By construction every pair shares at least 80 % of its photographs and one price within 2 % (the gallery exemption's test at decision time).

**Verdict: 224 SAME, 0 DIFF, 0 UNSURE.**

What the read found:

- 10 pairs carry two DIFFERENT order codes. All ten are one agency's successive versions of one listing: Dašická, Pardubice (236110 then 238342), Písečná, Hradec Králové (235771 then 238338, the same agency, the same days) and Šemberova, Hradec Králové (00727 then 00729). The body is identical and states one area in both versions. On production the Šemberova ads of both codes ran one after the other on the same three portals (2026-10-05 to 10-09, then 10-09 to 11-04) and already sit on one property (804378). So for these agencies a code that disagrees is a new version of a listing, not a second flat, and no guard on disagreeing codes belongs beside this dial.
- 35 pairs differ by one storey in `floor`: the portals' ground-floor convention; body, price and code agree.
- 15 pairs are two ads on ONE portal: one flat listed again (Polní, Jihlava: 57 then 52 m²; Na Veselí, Praha: 72 then 79 m²; Jungmannova and Jana Masaryka, Hradec Králové). Correction from the coordinator's re-read of 2026-11-28: the area did not change. The text names both figures of one flat, usable against total (Polní: "užitná 52, celková vč. sklepa a lodžie 57"), and the two versions carry different ones in the area column.
- Re-read independently by the coordinator on 2026-11-28 from production: 38 of 38 SAME (every 9th row from #3, all 15 one-portal rows, and Dašická). In every pair at least 84 % of one side's photos match the other side by pHash (Hamming 8 or less), and the description similarity is 0.78 to 1.00.
- The rest: the same order code on both sides or on one, the same body and price, and an area that differs between portals by 5 to 16 m² (usable against total floor area).

| # | block | ad | ad | portals | layout | area m² | price | floor | verdict | why |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 577626 | 23140 | 111127 | sreality / bazos | 3+1 | 63 / 70.6 | 6 050 000 | 2 / None | SAME | order code 26DB005 on one side, same body; identical body |
| 2 | 577626 | 62541 | 146770 | sreality / bazos | 2+kk | 32 / 35 | 11 000 | 4 | SAME | same body after the portal's headline |
| 3 | 577626 | 105457 | 111127 | idnes / bazos | 3+1 | 63 / 70.6 | 6 050 000 | 2 / None | SAME | order code 26db005 on one side, same body |
| 4 | 577626 | 111127 | 420274 | bazos / ceskereality | 3+1 | 70.6 / 63 | 6 050 000 | None / 3 | SAME | order code 26db005 on one side, same body; identical body |
| 5 | 577626 | 138829 | 146770 | idnes / bazos | 2+kk | 32 / 35 | 11 000 | 4 | SAME | order code 00403 on one side, same body |
| 6 | 577626 | 19350872 | 19357447 | sreality / bazos | 2+kk | 46 / 54 | 13 100 | 2 | SAME | order code 00508 on one side, same body |
| 7 | 568414 | 25443 | 121749 | sreality / idnes | 1+kk | 46 / 56 | 3 190 000 | 2 / 3 | SAME | same order code 5247; floor differs by one storey between portals |
| 8 | 568414 | 25443 | 365965 | sreality / realitymix | 1+kk | 46 / 56 | 3 190 000 | 2 | SAME | same order code 5247; identical body |
| 9 | 568414 | 77538 | 379609 | sreality / realitymix | 3+1 | 72 / 88 | 14 500 | 0 | SAME | same order code 986427; identical body |
| 10 | 568414 | 121749 | 340592 | idnes / bazos | 1+kk | 56 / 46 | 3 190 000 | 3 / None | SAME | order code 5247 on one side, same body |
| 11 | 568414 | 121749 | 420842 | idnes / ceskereality | 1+kk | 56 / 46 | 3 190 000 | 3 | SAME | same order code 5247 |
| 12 | 568414 | 121749 | 17975932 | idnes / bazos | 1+kk | 56 / 46 | 3 190 000 | 3 / None | SAME | order code 5247 on one side, same body |
| 13 | 568414 | 314904 | 376785 | sreality / realitymix | 3+1 | 63 / 73 | 12 800 | 3 | SAME | same order code N31242; identical body |
| 14 | 568414 | 315318 | 376785 | idnes / realitymix | 3+1 | 63 / 73 | 12 800 | 3 | SAME | same order code N31242 |
| 15 | 568414 | 340592 | 365965 | bazos / realitymix | 1+kk | 46 / 56 | 3 190 000 | None / 2 | SAME | order code 5247 on one side, same body; identical body |
| 16 | 568414 | 365965 | 420842 | realitymix / ceskereality | 1+kk | 56 / 46 | 3 190 000 | 2 / 3 | SAME | same order code 5247; floor differs by one storey between portals; identical body |
| 17 | 568414 | 365965 | 17975932 | realitymix / bazos | 1+kk | 56 / 46 | 3 190 000 | 2 / None | SAME | order code 5247 on one side, same body; identical body |
| 18 | 568414 | 379609 | 430909 | realitymix / ceskereality | 3+1 | 88 / 72 | 14 500 | 0 | SAME | same order code 986427; identical body |
| 19 | 568414 | 19025553 | 19025700 | idnes / ceskereality | 1+1 | 31 / 25 | 2 990 000 | 2 | SAME | same order code 403 |
| 20 | 568414 | 19025553 | 19027617 | idnes / sreality | 1+1 | 31 / 25 | 2 990 000 | 2 / 1 | SAME | same order code 403; floor differs by one storey between portals |
| 21 | 568414 | 19025700 | 19025796 | ceskereality / bazos | 1+1 | 25 / 31 | 2 990 000 | 2 / None | SAME | order code 403 on one side, same body; identical body |
| 22 | 568414 | 19025700 | 19031237 | ceskereality / realitymix | 1+1 | 25 / 31 | 2 990 000 | 2 / 1 | SAME | same order code 403; floor differs by one storey between portals |
| 23 | 568414 | 19025796 | 19027617 | bazos / sreality | 1+1 | 31 / 25 | 2 990 000 | None / 1 | SAME | order code 403 on one side, same body |
| 24 | 568414 | 19027617 | 19031237 | sreality / realitymix | 1+1 | 25 / 31 | 2 990 000 | 1 | SAME | same order code 403; identical body |
| 25 | 568414 | 19531480 | 19534543 | idnes / bazos | 2+1 | 56 / 61 | 12 500 | None / 0 | SAME | order code 31640 on one side, same body |
| 26 | 568414 | 19531692 | 19534543 | sreality / bazos | 2+1 | 56 / 61 | 12 500 | 0 | SAME | order code 31640 on one side, same body; identical body |
| 27 | 568414 | 19534543 | 19713646 | bazos / ceskereality | 2+1 | 61 / 56 | 12 500 | 0 | SAME | order code 31640 on one side, same body; identical body |
| 28 | 531057 | 25008 | 372062 | sreality / realitymix | 3+1 | 68 / 79 | 6 800 000 | 0 | SAME | same order code 100966; identical body |
| 29 | 531057 | 32291 | 372216 | sreality / realitymix | 2+kk | 41 / 46 | 5 999 000 | 1 | SAME | same order code 100950; identical body |
| 30 | 531057 | 110146 | 372062 | bazos / realitymix | 3+1 | 68 / 79 | 6 800 000 | 0 | SAME | order code 100966 on one side, same body |
| 31 | 531057 | 121575 | 372062 | idnes / realitymix | 3+1 | 68 / 79 | 6 800 000 | 0 | SAME | same order code 100966 |
| 32 | 531057 | 128950 | 372216 | idnes / realitymix | 2+kk | 41 / 46 | 5 999 000 | 1 | SAME | same order code 100950 |
| 33 | 531057 | 372062 | 520452 | realitymix / ceskereality | 3+1 | 79 / 68 | 6 800 000 | 0 | SAME | same order code 100966; identical body |
| 34 | 531057 | 372216 | 520454 | realitymix / ceskereality | 2+kk | 46 / 41 | 5 999 000 | 1 | SAME | same order code 100950; identical body |
| 35 | 531057 | 476769 | 478006 | sreality / bazos | 3+kk | 110 / 95 | 28 000 | 1 | SAME | order code 99634 on one side, same body; identical body |
| 36 | 531057 | 478006 | 479080 | bazos / realitymix | 3+kk | 95 / 110 | 28 000 | 1 | SAME | order code 6452 on one side, same body; identical body |
| 37 | 531057 | 478006 | 481185 | bazos / idnes | 3+kk | 95 / 110 | 28 000 | 1 | SAME | order code 99634 on one side, same body |
| 38 | 531057 | 478006 | 495821 | bazos / ceskereality | 3+kk | 95 / 110 | 28 000 | 1 | SAME | order code 6452 on one side, same body; identical body |
| 39 | 531057 | 537793 | 539747 | idnes / bazos | 2+1 | 48 / 54.2 | 13 900 | None / 0 | SAME | order code 6459 on one side, same body |
| 40 | 531057 | 537859 | 539747 | ceskereality / bazos | 2+1 | 48 / 54.2 | 13 900 | 0 | SAME | order code 6459 on one side, same body; identical body |
| 41 | 531057 | 538704 | 539747 | realitymix / bazos | 2+1 | 48 / 54.2 | 13 900 | 0 | SAME | order code 6459 on one side, same body; identical body |
| 42 | 531057 | 539747 | 540204 | bazos / sreality | 2+1 | 54.2 / 48 | 13 900 | 0 | SAME | order code 6459 on one side, same body; identical body |
| 43 | 531057 | 19374454 | 19665128 | ceskereality / bazos | 3+kk | 63 / 56.6 | 6 490 000 | 2 | SAME | order code 77672 on one side, same body |
| 44 | 563510 | 19552528 | 19558664 | idnes / bazos | 3+1 | 75 / 82 | 18 900 | 5 / None | SAME | order code 27969 on one side, same body |
| 45 | 563510 | 19552594 | 19558664 | sreality / bazos | 3+1 | 75 / 82 | 18 900 | 5 / None | SAME | order code 27969 on one side, same body; identical body |
| 46 | 563510 | 19644890 | 19648163 | idnes / bazos | 1+1 | 31 / 35.6 | 2 500 000 | 2 | SAME | order code 00766 on one side, same body |
| 47 | 563510 | 19644953 | 19648163 | sreality / bazos | 1+1 | 31 / 35.6 | 2 500 000 | 2 | SAME | order code 00766 on one side, same body |
| 48 | 563510 | 19648163 | 19704607 | bazos / ceskereality | 1+1 | 35.6 / 31 | 2 500 000 | 2 | SAME | order code 766 on one side, same body |
| 49 | 563510 | 19778213 | 19782987 | idnes / bazos | 1+kk | 20 / 22 | 2 390 000 | 2 | SAME | order code 01969 on one side, same body |
| 50 | 563510 | 19778230 | 19782987 | sreality / bazos | 1+kk | 20 / 22 | 2 390 000 | 2 | SAME | order code 01969 on one side, same body |
| 51 | 563510 | 19778292 | 19782987 | ceskereality / bazos | 1+kk | 20 / 22 | 2 390 000 | 2 | SAME | order code 1969 on one side, same body |
| 52 | 586846 | 50819 | 93103 | sreality / bezrealitky | 3+kk | 68 / 74 | 5 999 000 | 1 / 2 | SAME | floor differs by one storey between portals; identical body |
| 53 | 586846 | 50819 | 405007 | sreality / ceskereality | 3+kk | 68 / 74 | 5 999 000 | 1 / 2 | SAME | order code 1023003 on one side, same body; floor differs by one storey between portals; identical body |
| 54 | 586846 | 78643 | 143470 | sreality / bazos | 1+1 | 40 / 50 | 10 000 | 1 | SAME | order code 5269 on one side, same body; identical body |
| 55 | 586846 | 137162 | 143470 | idnes / bazos | 1+1 | 40 / 50 | 10 000 | 2 / 1 | SAME | order code 5269 on one side, same body; floor differs by one storey between portals |
| 56 | 586846 | 18969727 | 18978948 | bazos / sreality | 2+1 | 57 / 52 | 4200000 / 4190000 | 6 | SAME | identical body |
| 57 | 586846 | 18969727 | 19513729 | bazos / bazos | 2+1 | 57 / 52 | 4200000 / 4190000 | 6 | SAME | one portal, listed again; usable and total area of one flat; identical body |
| 58 | 586846 | 18969727 | 19632773 | bazos / bazos | 2+1 | 57 / 52 | 4200000 / 4190000 | 6 | SAME | one portal, listed again; usable and total area of one flat; identical body |
| 59 | 586846 | 18978948 | 19113285 | sreality / bazos | 2+1 | 52 / 57 | 4190000 / 4200000 | 6 | SAME | identical body |
| 60 | 586846 | 18978948 | 19697495 | sreality / bezrealitky | 2+1 | 52 / 57 | 4 190 000 | 6 / 5 | SAME | floor differs by one storey between portals; identical body |
| 61 | 586846 | 18978948 | 19727495 | sreality / idnes | 2+1 | 52 / 57 | 4 190 000 | 6 | SAME | order code 1090064 on one side, same body |
| 62 | 586846 | 18978948 | 19727579 | sreality / ceskereality | 2+1 | 52 / 57 | 4 190 000 | 6 | SAME | order code 1090064 on one side, same body; identical body |
| 63 | 586846 | 19113285 | 19513729 | bazos / bazos | 2+1 | 57 / 52 | 4200000 / 4190000 | 6 | SAME | one portal, listed again; usable and total area of one flat; identical body |
| 64 | 586846 | 19113285 | 19632773 | bazos / bazos | 2+1 | 57 / 52 | 4200000 / 4190000 | 6 | SAME | one portal, listed again; usable and total area of one flat; identical body |
| 65 | 586846 | 19513729 | 19697495 | bazos / bezrealitky | 2+1 | 52 / 57 | 4 190 000 | 6 / 5 | SAME | floor differs by one storey between portals; identical body |
| 66 | 586846 | 19513729 | 19727495 | bazos / idnes | 2+1 | 52 / 57 | 4 190 000 | 6 | SAME | order code 1090064 on one side, same body |
| 67 | 586846 | 19513729 | 19727579 | bazos / ceskereality | 2+1 | 52 / 57 | 4 190 000 | 6 | SAME | order code 1090064 on one side, same body; identical body |
| 68 | 586846 | 19632773 | 19697495 | bazos / bezrealitky | 2+1 | 52 / 57 | 4 190 000 | 6 / 5 | SAME | floor differs by one storey between portals; identical body |
| 69 | 586846 | 19632773 | 19727495 | bazos / idnes | 2+1 | 52 / 57 | 4 190 000 | 6 | SAME | order code 1090064 on one side, same body |
| 70 | 586846 | 19632773 | 19727579 | bazos / ceskereality | 2+1 | 52 / 57 | 4 190 000 | 6 | SAME | order code 1090064 on one side, same body; identical body |
| 71 | 490156 | 267844 | 269964 | sreality / idnes | 3+1 | 56 / 63 | 7 970 000 | 3 | SAME | same order code 5752706 |
| 72 | 490156 | 528587 | 530102 | sreality / realitymix | 2+kk | 60 / 50 | 25 000 | 4 | SAME | same order code 990285; identical body |
| 73 | 490156 | 530102 | 531258 | realitymix / ceskereality | 2+kk | 50 / 60 | 25 000 | 4 | SAME | same order code 990285; identical body |
| 74 | 490156 | 18628468 | 18628474 | idnes / sreality | 2+1 | 49 / 45 | 18 000 | 2 / 1 | SAME | same order code 237068; floor differs by one storey between portals |
| 75 | 490156 | 18628474 | 18628575 | sreality / ceskereality | 2+1 | 45 / 49 | 18 000 | 1 / 2 | SAME | same order code 237068; floor differs by one storey between portals; identical body |
| 76 | 490156 | 19750990 | 19804174 | sreality / ceskereality | 2+1 | 72 / 79 | 8 900 000 | 0 / -1 | SAME | same order code 989797; floor differs by one storey between portals; identical body |
| 77 | 490156 | 19750990 | 19804504 | sreality / ceskereality | 2+1 | 72 / 79 | 8 900 000 | 0 / -1 | SAME | same order code 989797; floor differs by one storey between portals; identical body |
| 78 | 490156 | 19754448 | 19804174 | ceskereality / ceskereality | 2+1 | 72 / 79 | 8 900 000 | -1 | SAME | same order code 989797; one portal, listed again; usable and total area of one flat; identical body |
| 79 | 490156 | 19754448 | 19804504 | ceskereality / ceskereality | 2+1 | 72 / 79 | 8 900 000 | -1 | SAME | same order code 989797; one portal, listed again; usable and total area of one flat; identical body |
| 80 | 490156 | 19776936 | 19804174 | ceskereality / ceskereality | 2+1 | 72 / 79 | 8 900 000 | -1 | SAME | same order code 989797; one portal, listed again; usable and total area of one flat; identical body |
| 81 | 490156 | 19776936 | 19804504 | ceskereality / ceskereality | 2+1 | 72 / 79 | 8 900 000 | -1 | SAME | same order code 989797; one portal, listed again; usable and total area of one flat; identical body |
| 82 | 555134 | 24170 | 373402 | sreality / realitymix | 3+1 | 69 / 63 | 5 799 990 | 2 | SAME | same order code 976336; identical body |
| 83 | 555134 | 28320 | 13627656 | sreality / bazos | 3+1 | 56 / 63 | 4 890 000 | 2 | SAME | identical body |
| 84 | 555134 | 105705 | 115286 | bazos / idnes | 3+kk | 104 / 92 | 6 390 000 | None / 2 | SAME | order code 937191 on one side, same body |
| 85 | 555134 | 105705 | 410469 | bazos / mmreality | 3+kk | 104 / 92 | 6 390 000 | None / 3 | SAME | identical body |
| 86 | 555134 | 115286 | 556267 | idnes / bazos | 3+kk | 92 / 104 | 6 390 000 | 2 / None | SAME | order code 937191 on one side, same body |
| 87 | 555134 | 125670 | 373402 | idnes / realitymix | 3+1 | 69 / 63 | 5 799 990 | 2 | SAME | same order code 976336 |
| 88 | 555134 | 319442 | 367189 | sreality / realitymix | 1+1 | 32 / 35 | 3 690 000 | 7 | SAME | same order code 135958; identical body |
| 89 | 555134 | 319442 | 403621 | sreality / ceskereality | 1+1 | 32 / 35 | 3 690 000 | 7 / 8 | SAME | same order code 135958; floor differs by one storey between portals; identical body |
| 90 | 555134 | 320292 | 367189 | idnes / realitymix | 1+1 | 32 / 35 | 3 690 000 | 7 | SAME | same order code 135958 |
| 91 | 555134 | 320292 | 403621 | idnes / ceskereality | 1+1 | 32 / 35 | 3 690 000 | 7 / 8 | SAME | same order code 135958; floor differs by one storey between portals |
| 92 | 555134 | 373402 | 402641 | realitymix / ceskereality | 3+1 | 63 / 69 | 5 799 990 | 2 | SAME | same order code 976336; identical body |
| 93 | 555134 | 373402 | 472142 | realitymix / idnes | 3+1 | 63 / 69 | 5 799 990 | 2 | SAME | same order code 976336 |
| 94 | 555134 | 410469 | 556267 | mmreality / bazos | 3+kk | 92 / 104 | 6 390 000 | 3 / None | SAME | identical body |
| 95 | 555134 | 476890 | 495797 | sreality / ceskereality | 2+1 | 53 / 58 | 4 990 000 | 3 / 4 | SAME | same order code 236110; floor differs by one storey between portals; identical body |
| 96 | 555134 | 476890 | 19704733 | sreality / ceskereality | 2+1 | 53 / 58 | 4 990 000 | 3 / 4 | SAME | same order code 236110; floor differs by one storey between portals; identical body |
| 97 | 555134 | 495797 | 19559739 | ceskereality / sreality | 2+1 | 58 / 53 | 4 990 000 | 4 / 3 | SAME | order codes 236110 / 238342: one agency's two versions of one listing (same body, same price); floor differs by one storey between portals; identical body |
| 98 | 555134 | 500132 | 500139 | ceskereality / bazos | 2+kk | 33 / 39 | 15 700 | 2 / None | SAME | order code 267 on one side, same body; identical body |
| 99 | 555134 | 500139 | 500441 | bazos / sreality | 2+kk | 39 / 33 | 15 700 | None / 2 | SAME | order code 267 on one side, same body; identical body |
| 100 | 555134 | 542898 | 543015 | idnes / bazos | 1+kk | 32 / 38 | 3 700 000 | 7 | SAME | order code 947426 on one side, same body |
| 101 | 555134 | 542985 | 543015 | ceskereality / bazos | 1+kk | 32 / 38 | 3 700 000 | 7 | SAME | order code 947426 on one side, same body; identical body |
| 102 | 555134 | 543015 | 543136 | bazos / mmreality | 1+kk | 38 / 32 | 3 700 000 | 7 | SAME | order code 947426 on one side, same body; identical body |
| 103 | 555134 | 11523078 | 11593370 | sreality / realitymix | 2+kk | 46 / 41 | 5 100 000 | 4 | SAME | same order code 990900; identical body |
| 104 | 555134 | 11536866 | 11593370 | idnes / realitymix | 2+kk | 46 / 41 | 5 100 000 | 4 | SAME | same order code 990900 |
| 105 | 555134 | 11565918 | 11593370 | ceskereality / realitymix | 2+kk | 47 / 41 | 5 100 000 | 4 | SAME | same order code 990900 |
| 106 | 555134 | 18353695 | 18571529 | bazos / ceskereality | 1+kk | 48 / 40 | 11 500 | 1 | SAME | order code 30670 on one side, same body; identical body |
| 107 | 555134 | 18353695 | 18664738 | bazos / sreality | 1+kk | 48 / 40 | 11 500 | 1 | SAME | order code 30999 on one side, same body; identical body |
| 108 | 555134 | 18353695 | 18664781 | bazos / idnes | 1+kk | 48 / 40 | 11 500 | 1 | SAME | order code 30999 on one side, same body |
| 109 | 555134 | 18353695 | 18665280 | bazos / ceskereality | 1+kk | 48 / 40 | 11 500 | 1 | SAME | order code 30670 on one side, same body; identical body |
| 110 | 555134 | 18744003 | 18745702 | idnes / bazos | 1+kk | 36 / 30 | 3 790 000 | 6 / None | SAME | order code 2026-04 on one side, same body |
| 111 | 555134 | 18744029 | 18745702 | sreality / bazos | 1+kk | 36 / 30 | 3740000 / 3790000 | 6 / None | SAME | order code 2026-04 on one side, same body; identical body |
| 112 | 555134 | 18933035 | 18938463 | sreality / bazos | 2+kk | 59 / 69 | 16 000 | 5 | SAME | order code 03336 on one side, same body |
| 113 | 555134 | 18933204 | 18938463 | idnes / bazos | 2+kk | 59 / 69 | 16 000 | 5 | SAME | order code 03336 on one side, same body |
| 114 | 555134 | 18933338 | 18938463 | ceskereality / bazos | 2+kk | 59 / 69 | 16 000 | 5 | SAME | order code 3336 on one side, same body |
| 115 | 555134 | 19076798 | 19079133 | bazos / idnes | 1+kk | 30 / 36 | 3 740 000 | None / 6 | SAME | order code 2026-04 on one side, same body |
| 116 | 555134 | 19161192 | 19168314 | sreality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 117 | 555134 | 19161192 | 19198373 | sreality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 118 | 555134 | 19161192 | 19274075 | sreality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 119 | 555134 | 19161372 | 19168314 | ceskereality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 120 | 555134 | 19161372 | 19198373 | ceskereality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 121 | 555134 | 19161372 | 19274075 | ceskereality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 122 | 555134 | 19166578 | 19168314 | mmreality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 123 | 555134 | 19166578 | 19198373 | mmreality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 124 | 555134 | 19166578 | 19274075 | mmreality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 125 | 555134 | 19168314 | 19192300 | bazos / idnes | 1+kk | 30 / 36 | 12 000 | 3 | SAME | order code 956698 on one side, same body |
| 126 | 555134 | 19168314 | 19273438 | bazos / idnes | 1+kk | 30 / 36 | 12 000 | 3 | SAME | order code 956698 on one side, same body |
| 127 | 555134 | 19192001 | 19198373 | ceskereality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 128 | 555134 | 19192001 | 19274075 | ceskereality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 129 | 555134 | 19192300 | 19198373 | idnes / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body |
| 130 | 555134 | 19192300 | 19274075 | idnes / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body |
| 131 | 555134 | 19198373 | 19265344 | bazos / ceskereality | 1+kk | 30 / 36 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 132 | 555134 | 19198373 | 19269117 | bazos / ceskereality | 1+kk | 30 / 36 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 133 | 555134 | 19198373 | 19273438 | bazos / idnes | 1+kk | 30 / 36 | 12 000 | 3 | SAME | order code 956698 on one side, same body |
| 134 | 555134 | 19265344 | 19274075 | ceskereality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 135 | 555134 | 19269117 | 19274075 | ceskereality / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body; identical body |
| 136 | 555134 | 19273438 | 19274075 | idnes / bazos | 1+kk | 36 / 30 | 12 000 | 3 | SAME | order code 956698 on one side, same body |
| 137 | 555134 | 19518827 | 19519214 | sreality / bazos | 3+1 | 107 / 90.2 | 7 680 000 | 4 / None | SAME | order code 31626 on one side, same body; identical body |
| 138 | 555134 | 19559739 | 19704733 | sreality / ceskereality | 2+1 | 53 / 58 | 4 990 000 | 3 / 4 | SAME | order codes 238342 / 236110: one agency's two versions of one listing (same body, same price); floor differs by one storey between portals; identical body |
| 139 | 555134 | 19685321 | 19685431 | sreality / bazos | 3+1 | 107 / 90.2 | 6 980 000 | 4 / None | SAME | order code 31774 on one side, same body; identical body |
| 140 | 555134 | 19685431 | 19704720 | bazos / ceskereality | 3+1 | 90.2 / 107 | 6 980 000 | None / 4 | SAME | order code 31774 on one side, same body; identical body |
| 141 | 555134 | 19691977 | 19693661 | sreality / bazos | 3+1 | 68 / 61 | 5 300 000 | 1 / None | SAME | order code 31762 on one side, same body; identical body |
| 142 | 555134 | 19692605 | 19693661 | idnes / bazos | 3+1 | 68 / 61 | 5 300 000 | 1 / None | SAME | order code 31762 on one side, same body |
| 143 | 555134 | 19693661 | 19704974 | bazos / ceskereality | 3+1 | 61 / 68 | 5 300 000 | None / 1 | SAME | order code 31762 on one side, same body; identical body |
| 144 | 569810 | 58484 | 151331 | sreality / bazos | 2+kk | 59 / 70 | 18 500 | 1 / None | SAME | order code N117925 on one side, same body; identical body |
| 145 | 569810 | 68763 | 113818 | sreality / idnes | 3+kk | 68 / 75 | 7 200 000 | 0 / 1 | SAME | same order code 235771; floor differs by one storey between portals |
| 146 | 569810 | 68763 | 401599 | sreality / ceskereality | 3+kk | 68 / 75 | 7 200 000 | 0 / 1 | SAME | same order code 235771; floor differs by one storey between portals; identical body |
| 147 | 569810 | 68763 | 19557471 | sreality / idnes | 3+kk | 68 / 75 | 7 200 000 | 0 / 1 | SAME | order codes 235771 / 238338: one agency's two versions of one listing (same body, same price); floor differs by one storey between portals |
| 148 | 569810 | 68763 | 19704945 | sreality / ceskereality | 3+kk | 68 / 75 | 7 200 000 | 0 / 1 | SAME | same order code 235771; floor differs by one storey between portals; identical body |
| 149 | 569810 | 113818 | 19557651 | idnes / sreality | 3+kk | 75 / 68 | 7 200 000 | 1 / 0 | SAME | order codes 235771 / 238338: one agency's two versions of one listing (same body, same price); floor differs by one storey between portals |
| 150 | 569810 | 114120 | 366250 | idnes / realitymix | 1+1 | 59 / 50 | 4 790 000 | 3 | SAME | same order code 85218 |
| 151 | 569810 | 173412 | 185726 | bazos / sreality | 3+kk | 75 / 67 | 19 800 | None / 11 | SAME | identical body |
| 152 | 569810 | 324663 | 356687 | sreality / idnes | dum | 55 / 60 | 5198000 / 5190000 | None | SAME | order code 1 on one side, same body |
| 153 | 569810 | 339630 | 356687 | sreality / idnes | dum | 55 / 60 | 5 190 000 | None | SAME | order code 1 on one side, same body |
| 154 | 569810 | 366250 | 401418 | realitymix / ceskereality | 1+1 | 50 / 59 | 4 790 000 | 3 | SAME | same order code 85218; identical body |
| 155 | 569810 | 401599 | 19557651 | ceskereality / sreality | 3+kk | 75 / 68 | 7 200 000 | 1 / 0 | SAME | order codes 235771 / 238338: one agency's two versions of one listing (same body, same price); floor differs by one storey between portals; identical body |
| 156 | 569810 | 518773 | 519359 | ceskereality / realitymix | 4+kk | 123 / 111 | 32 000 | 4 | SAME | same order code 990144; identical body |
| 157 | 569810 | 519002 | 519359 | sreality / realitymix | 4+kk | 123 / 111 | 32 000 | 4 | SAME | same order code 990144; identical body |
| 158 | 569810 | 17905394 | 17972936 | bazos / realitymix | 2+kk | 56.5 / 46 | 16 000 | None / 1 | SAME | order code HK22622H on one side, same body |
| 159 | 569810 | 17905394 | 18356393 | bazos / ceskereality | 2+kk | 56.5 / 46 | 16 000 | None / 1 | SAME | order code N02389 on one side, same body |
| 160 | 569810 | 17905394 | 18591806 | bazos / sreality | 2+kk | 56.5 / 46 | 16 000 | None / 1 | SAME | order code HK22622H on one side, same body |
| 161 | 569810 | 17972936 | 19387096 | realitymix / bazos | 2+kk | 46 / 56.5 | 16 000 | 1 / None | SAME | order code HK22622H on one side, same body |
| 162 | 569810 | 18331221 | 18486751 | bazos / idnes | 2+kk | 59 / 52 | 15 500 | None / 2 | SAME | order code N13660 on one side, same body |
| 163 | 569810 | 18331221 | 18570236 | bazos / ceskereality | 2+kk | 59 / 52 | 15 500 | None / 3 | SAME | order code N13660 on one side, same body; identical body |
| 164 | 569810 | 18331221 | 18598424 | bazos / sreality | 2+kk | 59 / 52 | 15 500 | None / 2 | SAME | order code N13660 on one side, same body; identical body |
| 165 | 569810 | 18331221 | 19631559 | bazos / idnes | 2+kk | 59 / 52 | 15 500 | None / 2 | SAME | order code N13660 on one side, same body |
| 166 | 569810 | 18331221 | 19713468 | bazos / ceskereality | 2+kk | 59 / 52 | 15 500 | None / 3 | SAME | order code N13660 on one side, same body; identical body |
| 167 | 569810 | 18356393 | 19387096 | ceskereality / bazos | 2+kk | 46 / 56.5 | 16 000 | 1 / None | SAME | order code N02389 on one side, same body |
| 168 | 569810 | 18428540 | 18561897 | bazos / realitymix | 2+1 | 73 / 80 | 6 990 000 | 3 | SAME | order code 119520 on one side, same body; identical body |
| 169 | 569810 | 18428540 | 18577512 | bazos / ceskereality | 2+1 | 73 / 80 | 6 990 000 | 3 / 4 | SAME | order code N119520 on one side, same body; floor differs by one storey between portals; identical body |
| 170 | 569810 | 18428540 | 18605997 | bazos / sreality | 2+1 | 73 / 80 | 6 990 000 | 3 | SAME | order code N119520 on one side, same body; identical body |
| 171 | 569810 | 18486751 | 19634080 | idnes / bazos | 2+kk | 52 / 59 | 15 500 | 2 / None | SAME | order code N13660 on one side, same body |
| 172 | 569810 | 18570236 | 19634080 | ceskereality / bazos | 2+kk | 52 / 59 | 15 500 | 3 / None | SAME | order code N13660 on one side, same body; identical body |
| 173 | 569810 | 18591806 | 19387096 | sreality / bazos | 2+kk | 46 / 56.5 | 16 000 | 1 / None | SAME | order code HK22622H on one side, same body |
| 174 | 569810 | 18598424 | 19634080 | sreality / bazos | 2+kk | 52 / 59 | 15 500 | 2 / None | SAME | order code N13660 on one side, same body; identical body |
| 175 | 569810 | 18905407 | 18909736 | sreality / bazos | 3+1 | 54 / 60.9 | 5 790 000 | 3 / None | SAME | identical body |
| 176 | 569810 | 18909736 | 19521494 | bazos / bezrealitky | 3+1 | 60.9 / 54 | 5 790 000 | None / 3 | SAME | identical body |
| 177 | 569810 | 19078087 | 19079115 | sreality / idnes | 2+kk | 45 / 50 | 5 100 000 | 5 | SAME | same order code 237620 |
| 178 | 569810 | 19117898 | 19794221 | sreality / sreality | 1+kk | 30 / 35 | 10 000 | 0 | SAME | order code NM03489 on one side, same body; one portal, listed again; usable and total area of one flat; identical body |
| 179 | 569810 | 19117898 | 19800997 | sreality / bazos | 1+kk | 30 / 35 | 10 000 | 0 | SAME | order code NM03489 on one side, same body; identical body |
| 180 | 569810 | 19154462 | 19154656 | realitymix / bazos | 3+kk | 63 / 68.5 | 6 990 000 | 0 | SAME | order code 321 on one side, same body; identical body |
| 181 | 569810 | 19160607 | 19220233 | idnes / idnes | 3+1 | 62 / 73 | 5 990 000 | 2 | SAME | order codes 00727 / 00729: one agency's two versions of one listing (same body, same price); one portal, listed again; usable and total area of one flat |
| 182 | 569810 | 19160607 | 19222863 | idnes / sreality | 3+1 | 62 / 73 | 5 990 000 | 2 | SAME | order codes 00727 / 00729: one agency's two versions of one listing (same body, same price) |
| 183 | 569810 | 19160607 | 19224440 | idnes / bazos | 3+1 | 62 / 73 | 5 990 000 | 2 / None | SAME | order code 00727 on one side, same body |
| 184 | 569810 | 19163832 | 19220233 | bazos / idnes | 3+1 | 62 / 73 | 5 990 000 | None / 2 | SAME | order code 00729 on one side, same body |
| 185 | 569810 | 19163832 | 19222863 | bazos / sreality | 3+1 | 62 / 73 | 5 990 000 | None / 2 | SAME | order code 00729 on one side, same body |
| 186 | 569810 | 19163832 | 19224440 | bazos / bazos | 3+1 | 62 / 73 | 5 990 000 | None | SAME | one portal, listed again; usable and total area of one flat |
| 187 | 569810 | 19167658 | 19220233 | sreality / idnes | 3+1 | 62 / 73 | 5 990 000 | 2 | SAME | order codes 00727 / 00729: one agency's two versions of one listing (same body, same price) |
| 188 | 569810 | 19167658 | 19222863 | sreality / sreality | 3+1 | 62 / 73 | 5 990 000 | 2 | SAME | order codes 00727 / 00729: one agency's two versions of one listing (same body, same price); one portal, listed again; usable and total area of one flat; identical body |
| 189 | 569810 | 19167658 | 19224440 | sreality / bazos | 3+1 | 62 / 73 | 5 990 000 | 2 / None | SAME | order code 00727 on one side, same body |
| 190 | 569810 | 19247762 | 19253590 | sreality / bazos | 1+kk | 30 / 35 | 4 190 000 | 0 / None | SAME | order code 0667 on one side, same body; identical body |
| 191 | 569810 | 19248549 | 19253590 | ceskereality / bazos | 1+kk | 30 / 35 | 4 190 000 | 0 / None | SAME | order code 667 on one side, same body; identical body |
| 192 | 569810 | 19302493 | 19312890 | idnes / sreality | 2+kk | 55 / 48 | 13 500 | 13 / 12 | SAME | same order code 247; floor differs by one storey between portals |
| 193 | 569810 | 19368034 | 19368061 | idnes / sreality | 1+1 | 36 / 41 | 4 190 000 | 0 | SAME | same order code N1679 |
| 194 | 569810 | 19368034 | 19388623 | idnes / bazos | 1+1 | 36 / 41 | 4 190 000 | 0 | SAME | order code N1679 on one side, same body |
| 195 | 569810 | 19368034 | 19485856 | idnes / ceskereality | 1+1 | 36 / 41 | 4 190 000 | 0 / 1 | SAME | same order code N1679; floor differs by one storey between portals |
| 196 | 569810 | 19368034 | 19704947 | idnes / ceskereality | 1+1 | 36 / 41 | 4 190 000 | 0 / 1 | SAME | same order code N1679; floor differs by one storey between portals |
| 197 | 569810 | 19368034 | 19754429 | idnes / ceskereality | 1+1 | 36 / 41 | 4 190 000 | 0 / 1 | SAME | same order code N1679; floor differs by one storey between portals |
| 198 | 569810 | 19368061 | 19369765 | sreality / ceskereality | 1+1 | 41 / 36 | 4 190 000 | 0 / 1 | SAME | same order code N1679; floor differs by one storey between portals; identical body |
| 199 | 569810 | 19369765 | 19388623 | ceskereality / bazos | 1+1 | 36 / 41 | 4 190 000 | 1 / 0 | SAME | order code N1679 on one side, same body; floor differs by one storey between portals; identical body |
| 200 | 569810 | 19369765 | 19485856 | ceskereality / ceskereality | 1+1 | 36 / 41 | 4 190 000 | 1 | SAME | same order code N1679; one portal, listed again; usable and total area of one flat; identical body |
| 201 | 569810 | 19369765 | 19704947 | ceskereality / ceskereality | 1+1 | 36 / 41 | 4 190 000 | 1 | SAME | same order code N1679; one portal, listed again; usable and total area of one flat; identical body |
| 202 | 569810 | 19369765 | 19754429 | ceskereality / ceskereality | 1+1 | 36 / 41 | 4 190 000 | 1 | SAME | same order code N1679; one portal, listed again; usable and total area of one flat; identical body |
| 203 | 569810 | 19388292 | 19398970 | sreality / bazos | 1+1 | 32 / 35 | 13 000 | 1 / None | SAME | order code N/RSHK/293/26 on one side, same body; identical body |
| 204 | 569810 | 19388321 | 19398970 | ceskereality / bazos | 1+1 | 32 / 35 | 13 000 | 1 / None | SAME | order code RSHK-293-26 on one side, same body; identical body |
| 205 | 569810 | 19453064 | 19460261 | idnes / bazos | 3+1 | 57 / 63 | 18 500 | 0 | SAME | order code 02678 on one side, same body |
| 206 | 569810 | 19539602 | 19540859 | idnes / bazos | 3+1 | 73 / 62 | 5 690 000 | 2 / None | SAME | order code 00730 on one side, same body |
| 207 | 569810 | 19540859 | 19545798 | bazos / sreality | 3+1 | 62 / 73 | 5 690 000 | None / 2 | SAME | order code 00730 on one side, same body |
| 208 | 569810 | 19557471 | 19557651 | idnes / sreality | 3+kk | 75 / 68 | 7 200 000 | 1 / 0 | SAME | same order code 238338; floor differs by one storey between portals |
| 209 | 569810 | 19557651 | 19704945 | sreality / ceskereality | 3+kk | 68 / 75 | 7 200 000 | 0 / 1 | SAME | order codes 238338 / 235771: one agency's two versions of one listing (same body, same price); floor differs by one storey between portals; identical body |
| 210 | 569810 | 19609523 | 19783140 | bezrealitky / bazos | 1+kk | 36 / 29.9 | 4 680 000 | 12 / None | SAME | same body after the portal's headline |
| 211 | 569810 | 19619149 | 19632107 | sreality / bazos | 1+kk | 36 / 29.9 | 4 790 000 | 12 | SAME | identical body |
| 212 | 569810 | 19623255 | 19623401 | idnes / bazos | 3+1 | 79 / 70.9 | 6 690 000 | 2 / None | SAME | order code 92466 on one side, same body |
| 213 | 569810 | 19623255 | 19681474 | idnes / bazos | 3+1 | 79 / 70.9 | 6 690 000 | 2 / None | SAME | order code 92466 on one side, same body |
| 214 | 569810 | 19623401 | 19683876 | bazos / idnes | 3+1 | 70.9 / 79 | 6 690 000 | None / 2 | SAME | order code 92466 on one side, same body |
| 215 | 569810 | 19631559 | 19634080 | idnes / bazos | 2+kk | 52 / 59 | 15 500 | 2 / None | SAME | order code N13660 on one side, same body |
| 216 | 569810 | 19634046 | 19638325 | sreality / bazos | 1+kk | 34 / 28 | 3 990 000 | 0 | SAME | order code 00731 on one side, same body |
| 217 | 569810 | 19634080 | 19713468 | bazos / ceskereality | 2+kk | 59 / 52 | 15 500 | None / 3 | SAME | order code N13660 on one side, same body; identical body |
| 218 | 569810 | 19662962 | 19665022 | idnes / bazos | 2+kk | 53 / 48 | 6 290 000 | 2 / None | SAME | order code 00724 on one side, same body |
| 219 | 569810 | 19662978 | 19665022 | sreality / bazos | 2+kk | 53 / 48 | 6 290 000 | 2 / None | SAME | order code 00724 on one side, same body |
| 220 | 569810 | 19681474 | 19683876 | bazos / idnes | 3+1 | 70.9 / 79 | 6 690 000 | None / 2 | SAME | order code 92466 on one side, same body |
| 221 | 569810 | 19682952 | 19685512 | sreality / bazos | 1+kk | 34 / 28 | 3 690 000 | 0 | SAME | order code 00732 on one side, same body |
| 222 | 569810 | 19780086 | 19783140 | sreality / bazos | 1+kk | 36 / 29.9 | 4 680 000 | 12 / None | SAME | same body after the portal's headline |
| 223 | 569810 | 19791059 | 19795030 | bazos / sreality | 1+kk | 28 / 34 | 3 550 000 | 0 | SAME | order code 00733 on one side, same body |
| 224 | 569810 | 19795030 | 19797166 | sreality / bazos | 1+kk | 34 / 28 | 3 550 000 | 0 | SAME | order code 00733 on one side, same body |
