# 相關 Skill 使用方式

## media-use
用途：BGM、SFX、voice、captions 等媒體操作。
載入：`skill id="media-use"`
用法：SA3 產出作為 BGM/SFX 素材，再依 media-use 的 audio references 混音、字幕、輸出。

## hyperframes-audio
用途：在 HyperFrames composition 中處理已放置的音訊（ducking、mix、timing）。
載入：`skill id="hyperframes-audio"`
用法：SA3 生成的 cue 可直接作為 composition 音軌。

## audiocraft-audio-generation
用途：Meta AudioCraft（MusicGen/AudioGen）替代方案；其文件明確把 Stable Audio 列為更長商用音樂的替代。
載入：`skill id="audiocraft-audio-generation"`
用法：對照或快速原型。

## childrens-fr-zh-audio
用途：兒童有聲書管線；SA3 可作為 BGM 底樂，但人聲仍需 TTS/錄音。
載入：`skill id="childrens-fr-zh-audio"`

## video-shotcraft
用途：將前端/網頁轉為影片時的 shot card 與音效節奏規劃；可引用 SA3 生成的 SFX。
載入：`skill id="video-shotcraft"`

## 使用流程
1. 用 SA3 生成音訊素材。
2. 載入對應 skill。
3. 依 skill 的 phased workflow 執行後製、混音、字幕、輸出。