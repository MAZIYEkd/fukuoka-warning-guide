# Fixtures

All telegrams are real files of the Japan Meteorological Agency (JMA). Only sections and municipalities that no test reads were cut out, to keep the files small. `fukuoka/20270101024947_0_VPWW58_400000.xml` is complete, so that the choice of the right section is tested too.

| Folder | Source |
| --- | --- |
| `yokohama/` | JMA's sample timelines for heavy rain, landslide and storm surge (`20260323_sample_timeline_*.zip`) from the [technical information page](https://www.jma.go.jp/jma/kishou/know/bosai/keiho-update2026/tech-info/index.html). They cover all levels from 2 to 5 and back. JMA made them for Yokohama; `replay.json` says which municipality of Fukuoka stands in for which. |
| `test/` | A test telegram (status 試験) for Fukuoka Prefecture from `20260407_chuukeihou_test.zip`, same page. |
| `flood/` | Samples for the rivers Onga and Yabe from `20260529_sample_newriver.zip`, and the training telegrams (status 訓練) for the river Tone from `20260407_shiteikasen_test.zip`, same page. |
| `fukuoka/` | Live telegrams of 26 December 2026 to 1 January 2027 from https://www.data.jma.go.jp/developer/xml/data/. |
| `aggregate/` | The aggregate telegram of 1 January 2027, 13:40, and the data of JMA's warning page two minutes earlier. |
| `feed/` | Seven entries of `extra.xml`, 1 January 2027. |

The samples have no official file names of the feed, so theirs were made from the time in the telegram.

JMA has published no sample of a cancelled (取消) or corrected (訂正) telegram, and none of the 1,906 live telegrams of that week was one. The tests make them from real telegrams by changing `InfoType`. How JMA fills in the rest of such a telegram is therefore an assumption.
