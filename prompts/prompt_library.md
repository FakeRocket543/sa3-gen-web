# SA3 Prompt Library（音效／短音樂）

## 使用原則
- 情緒優先，調性驗收。
- 正面描述取代負面否定。
- 避免 `tension, pressure, minor, muted, low drone, metallic tick` 當主詞。
- 生成 raw，手動調 fader，不要自動增益。

## 音樂模板
- 企業形象：`corporate score, warm open confident resolved, D major, piano and strings, all instruments from first bar, continuous ensemble, constant density, no minor colour`
- 紀實訪談：`doc reportage, solo cello and felt piano, dry close studio, sparse layers, observe rather than announce, D major, no driving pulse`
- 史詩 buildup：`Impending tribal, epic orchestral buildup`
- Lo-fi：`lofi house loop, 120 BPM, warm bass, soft drums, vinyl crackle`
- Ambient：`ambient drone, evolving pads, no drums, no vocals, spacious reverb`
- 新聞底樂：`news bed, steady pulse, clean synth, neutral tone, no dramatic hits`
- Podcast 片頭：`podcast intro, bright acoustic guitar, light percussion, upbeat and friendly`
- 浪漫鋼琴：`romantic piano solo, gentle arpeggios, warm reverb, emotional but restrained`
- 電子舞曲：`upbeat electronic dance music, synth leads, punchy drums, energetic`
- 爵士三重奏：`jazz trio, upright bass, brushed drums, piano comping, smoky club`
- 民謠吉他：`acoustic folk guitar, warm strumming, light percussion, heartfelt`
- 科幻太空：`sci-fi space ambience, evolving synths, distant pulses, vast reverb`
- 恐怖懸疑：`suspenseful strings, dissonant clusters, low rumble, tension without jump scares`
- 兒童活潑：`playful children's music, xylophone, pizzicato strings, bright major key`
- 遊戲 Boss：`epic boss battle, heavy percussion, brass stabs, fast tempo, intense`
- 復古 80s：`retro 80s synthwave, analog synth, gated reverb drums, neon mood`

## 音效模板
- 腳步與關門：`footsteps on gravel, then a door slamming`
- 雨聲環境：`rain on roof, distant thunder, calm ambience`
- 風聲空間：`wind ambience, soft gusts, open space`
- 機械按鍵：`mechanical keyboard typing, crisp clicks`
- 滑鼠點擊：`mouse click, soft UI tap`
- 電話鈴聲：`telephone ring, classic bell, short`
- 汽車引擎：`car engine idle, low rumble, street ambience`
- 人群環境：`crowd ambience, distant chatter, city`
- 火堆燃燒：`campfire crackle, warm fire, night ambience`
- 倒水聲：`water pouring into glass, splashes`
- 玻璃破碎：`glass shattering, sharp impact`
- 爆炸：`explosion, deep boom, debris`
- 科幻雷射：`sci-fi laser shot, zap, electronic`
- UI 提示音：`short UI beep, clean, modern`
- 狗吠：`dog barking, outdoor`
- 鳥鳴：`bird chirping, morning, light reverb`
- 海浪：`ocean waves, surf, calm`
- 森林環境：`forest ambience, birds, wind in trees`
- 城市交通：`city traffic, horns distant, urban`

## 參數建議
- 音樂：seconds 10–30，steps 8，cfg 1.0–3.0
- 音效：seconds 3–8，steps 4–8
- medium 品質較佳但較慢；sm-* 快速
- seed 固定可重現；不同 seed 是不同 realization