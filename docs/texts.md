# Where the texts come from

The explanations in `warning_guide/texts/*.toml` are fixed templates. Nothing is generated or translated at run time. They were written from the documents below, read on 1 January 2027. No official and no professional translator has reviewed them.

## Names, codes and levels

- Levels, the new names and the table of old and new names: [outline_info2026.pdf](https://www.jma.go.jp/jma/kishou/know/bosai/keiho-update2026/pdf/outline_info2026.pdf), pages 1, 4 and 8.
- Codes and telegram formats: [technical information](https://www.jma.go.jp/jma/kishou/know/bosai/keiho-update2026/tech-info/index.html) for the 2026 change, with samples and code tables.
- English names: [english_info2026.pdf](https://www.jma.go.jp/jma/kishou/know/bosai/keiho-update2026/pdf/english_info2026.pdf).
- Chinese names, and English and Chinese names of places: JMA's [multilingual glossary](https://www.data.jma.go.jp/multi/).
- Colours: JMA's own [warning page](https://www.jma.go.jp/bosai/warning/).

## Meanings and actions

- What each level means, what to do, and that people should decide for themselves even without an evacuation instruction: [防災気象情報と警戒レベルとの対応](https://www.jma.go.jp/jma/kishou/know/bosai/alertlevel.html).
- What each warning covers and how long before the event it is issued: [気象警報・注意報の種類](https://www.jma.go.jp/jma/kishou/know/bosai/warning_kind.html).
- Emergency warnings: [特別警報について](https://www.jma.go.jp/jma/kishou/know/tokubetsu-keiho/index.html).
- Behaviour in rain, near slopes and near rivers: [ame_chuui_p5](https://www.jma.go.jp/jma/kishou/know/ame_chuui/ame_chuui_p5.html), [p7](https://www.jma.go.jp/jma/kishou/know/ame_chuui/ame_chuui_p7.html) and [p10](https://www.jma.go.jp/jma/kishou/know/ame_chuui/ame_chuui_p10.html).
- Thunder: [雷から身を守るには](https://www.jma.go.jp/jma/kishou/know/toppuu/thunder4-3.html).
- English names of the evacuation information: the Cabinet Office's [leaflets](https://www.bousai.go.jp/oukyu/hinanjouhou/r3_hinanjouhou_guideline/evacuation_en.html).

## What has no source of this kind

- The advice for kinds without a level (winter tyres, fog lights, wrapping water pipes and so on) is ordinary safety advice, written for this project.
- The easy Japanese and the Chinese sentences are this project's own wording. The Chinese names of the municipal evacuation information (避难指示, 老年人等避难, 紧急安全确保) still have to be compared with the Cabinet Office's Chinese leaflet, which was not reachable from the machine this was written on.
- JMA's Chinese name for 土砂災害 is 土石流, and for 高潮 it is 暴潮. Mainland readers know these as 滑坡、泥石流 and 风暴潮. The pages use JMA's term in the name of the warning, so that it matches other sources in Japan, and the usual words in the explanation. The Japanese name always stands next to it.
- JMA's glossary has 闪电注意报. The pages say 雷电注意报, which is the usual word.

## Rules for changes

- All four files change together. `tests/test_texts.py` fails if a code has no text in one of them.
- No sentence may read like an evacuation order. The same test looks for such phrases. Where a level has an official action such as "All residents should evacuate from affected areas", the page says right below it that this is not an evacuation instruction.
- A JMA warning is never called an evacuation instruction, and nothing is said about open shelters.

## Terms of use

JMA's website is under the Public Data License 1.0. Reposting and explaining warnings needs no permit as long as it is clear that they were issued by JMA, the service does not carry the agency's name, and it adds no warning or forecast of its own ([JMA's answer](https://www.jma.go.jp/jma/kishou/minkan/q_a_m.html)).
