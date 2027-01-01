# Measurements

All of this was measured on 1 January 2027, a quiet winter day, from a machine that is not in Google's Tokyo region.

## Is the state right?

`tools/replay.py` takes every telegram of the new types in JMA's feed of the last seven days, for all of Japan, and sends it through the parser and the engine of this service. It then makes two comparisons with data that took no part in the replay.

Telegrams: 1,905 (VPWW55 heavy rain 2, VPWW56 landslide 13, VPWW57 storm surge 4, VPWW58 wind 592, VPWW59 waves 425, VPWW60 snow 294, VPWW61 others 575).

Final state against the data behind JMA's own warning page, 14:37 Japan time:

| | Municipalities | With something in force | Same | Different |
| --- | ---: | ---: | ---: | ---: |
| Fukuoka Prefecture | 60 | 33 | 60 | 0 |
| All of Japan | 1,805 | 1,685 | 1,805 | 0 |

State at 228 moments of the week against the aggregate telegram of that moment, for each municipality and warning family that the telegrams say something about:

| | Comparisons |
| --- | ---: |
| Same | 1,364,824 |
| of which something was in force | 424,171 |
| Different, telegram issued in the same minute as the aggregate or one minute later | 484 |
| Different for any other reason | 0 |

The 484 are warnings that were not in the snapshot yet. They are why the service lets an aggregate overrule only what is at least five minutes older.

To see whether the comparison would notice an error, the same program was run with every 50th telegram left out (38 of 1,905). It then reports 7,471 differences in the second comparison and 58 municipalities in the first.

What this does not show: the week had only 19 telegrams about hazards with an alert level, and none about a river. No live telegram was a correction, a cancellation or a test. Level 4 and 5, floods and training telegrams are tested with JMA's samples only. There is no aggregate for rivers to compare with.

Run it again with

    uv run python tools/replay.py fetch
    uv run python tools/replay.py compare

## How long does a warning take?

A logger asked for `extra.xml` once a minute from 13:12 to 15:09 Japan time and noted when a telegram was listed for the first time. The 762 telegrams that were there at the start are left out. 48 telegrams came after that, at 12 different moments, all of them from the warning family of types (old and new format). `tools/delay.py` computes:

| Seconds until the telegram was first seen in the feed | Lowest | Median | 90% | Highest |
| --- | ---: | ---: | ---: | ---: |
| From the time of issue, which JMA gives in whole minutes | 58 | 118 | 118 | 118 |
| From the time JMA's system sent it | 32 | 66 | 108 | 113 |

The logger asks at second 58 of every minute, which is why the first row has only two values. Up to 60 seconds of each value come from asking once a minute. This service does the same, so the time until a warning is on the page should be similar. 12 moments on one afternoon are few, and nothing is known yet about a night with many warnings.

The running service measures the whole way, from the issue to its own database, for every new telegram and shows it on the status page.

## The aggregate telegram

JMA sends VPWS50 every ten minutes, whatever the weather. In the seven days before the measurement there were 1,008 of them. The time between two was 10.0 minutes in the median, 6.2 at least and 13.9 at most. The service calls its data old if there is none for 35 minutes.

## Size of the pages

A municipality at level 4 is 4.8 to 5.8 KB compressed, depending on the language, in one request. The list of all municipalities is 4.8 KB.
