# read-mosaic · 马赛克文字辨读

一款用于分析中文截图的 **Codex 技能**，也可以直接用 Python 运行。它把候选文字按截图里的方式重新打码，再逐格比较，找出哪些读法符合留下的像素。

最适合 **规则方块马赛克、等宽中文、同图还有清晰样字** 的截图。多个字符可能产生完全一样的色块，这时只能给出候选。

[在 Codex 中使用](#codex) · [运行示例](#demo) · [破解原理](#how) · [分析自己的截图](#custom)

<a id="codex"></a>
## 在 Codex 中使用

将下面这句话发给 Codex，安装仓库根目录的技能。

> 请用 `$skill-installer` 安装 https://github.com/Xx-77-Star/read-mosaic 根目录的技能，名称为 `read-mosaic`。请确认运行脚本的 Python 环境已安装 Pillow 和 NumPy。

安装后，附上原始分辨率的截图，直接问「打码的地方写了什么？」也可以点名调用。

> `$read-mosaic` 帮我看第四条消息。先给出能辨认的片段，分不清的字和标点请保留候选。

如果技能没有出现，重启 Codex 后再试。安装位置和调用方式见 [Codex 技能文档](https://developers.openai.com/codex/skills)。

<a id="demo"></a>
## 跑一个例子

下图是合成的聊天记录。试着读出第四条消息，留意两个重复的字组。

<img src="examples/chat.png" width="432" alt="合成聊天截图，双方正在确认公园见面地点，第四条消息被方块马赛克遮住">

**候选读法为「北门〔，／！〕北门〔，／！〕别去南门」。** 八个汉字都能与同图中的清晰样字对上。两个标点所在的字格各有 16 个采样点，全部落在背景上。单凭这些色块，逗号、感叹号和两者混用都说得通。

### 用命令行复现

需要 Git 和 Python 3，建议使用 Python 3.12 或更新版本。以下命令适用于 macOS 和 Linux，无需安装 Codex。

```sh
git clone https://github.com/Xx-77-Star/read-mosaic.git
cd read-mosaic
python3 -m venv .venv
. .venv/bin/activate
python -m pip install Pillow numpy

python scripts/mosaic.py scan examples/chat.png 88 448 584 520
python scripts/mosaic.py match examples/chat.png examples/chat.json
```

`scan` 找网格，`match` 按[示例参数](examples/chat.json)比较候选并输出 JSON。这张图的网格为 `[12, 12, 0, 0]`，每个字格宽 48 像素。查看 `queries`，能看到以下四个预设候选的实测结果。

| 候选句 | 逐字误差的平均值 `mean_rmse` |
| --- | ---: |
| 北门，北门，别去南门 | 0.0004 |
| 北门！北门！别去南门 | 0.0004 |
| 北门。北门。别去南门 | 0.0400 |
| 南门，南门，别去北门 | 0.2472 |

前两句并列。换成句号后，部分采样点碰到了笔画，所以误差变大。**误差越低，候选与观测越接近。分数不能当作还原概率。** 这里只比较给定候选，未穷举所有可能的句子。

<a id="how"></a>
## 破解原理

一种常见的打码方式会从每个方块里取一个像素，用它的颜色填满整块。假设一个字占 48 × 48 像素，马赛克方块为 12 × 12 像素，两者边界刚好对齐。这样仅剩 **4 × 4 个采样点**。如果知道这些点在字格的什么位置，就能检验一个字是否与它们相符。

1. **定位方块。** [网格探测](scripts/grid.py)统计横向、纵向亮度跳变的位置，估计方块间距和边界偏移。单轴证据不足时会尝试正方形假设，并在结果里提示。
2. **对齐字形。** [字体校准](scripts/glyphs.py)优先利用截图里同字号的清晰字。对于没有原样可比的字，用可用字体拟合字号、字重、基线和横向位置。
3. **模拟取色。** [匹配脚本](scripts/mosaic.py)提取每个平坦色块内部的灰度中位数，再到候选字形对应的方块中心取样。把背景和笔画灰度归一化后，计算有效位置的均方根误差。露出的笔画也能作为额外证据。
4. **保留歧义。** 脚本逐格列出相近候选。Codex 再结合前后文组织读法，区分可见内容和语义推测。聊天中平常很少用标点，也不能排除某个位置恰好是逗号。

<a id="custom"></a>
## 分析自己的截图

使用 Codex 时可以让它测量坐标。手动运行时，先把 [chat.json](examples/chat.json) 复制为仓库外的 `job.json`，按你的截图修改。坐标以原图左上角为原点，框不含右边界和下边界。

| 参数 | 如何填写 |
| --- | --- |
| `box` | 打码区的 `[左, 上, 右, 下]`。略留背景，避开头像和气泡边框。 |
| `line` | `[首个字格左边, 字格顶部, 字距, 总格数]`。全角标点也占一格。用几枚相邻清晰字估算字距。 |
| `colors` | `[背景灰度, 笔画灰度]`，取值 0–255。可从同色的清晰消息取样。 |
| `refs` | 清晰样字列表。每项填 `[起点 x, 起点 y, "清晰文本"]`，底色不同时可在后面再填该行的背景和笔画灰度。 |
| `queries` | 可选。每个候选句必须与格数相符。没有整句猜测时可删去此项，设置 `"common": true` 扩展到 GB2312 一级汉字。 |

假设图片和参数文件都在仓库上一级目录，在仓库根目录执行以下命令。

```sh
python scripts/mosaic.py match ../masked.png ../job.json
```

先看 `notes` 和 `fit.ref_rmse`，再看 `positions`。其中 `from_image` 表示同图样字，`from_font` 表示模拟字形中的重点候选，`punctuation` 单列可能的标点。若 `grid` 为 `null`，试着缩小探测框、排除干扰。仍找不到稳定网格时，保留未知位置。

如果另有尺寸和位置一致的清晰原图，可以检验哪种取色方式更符合这张图。

```sh
python scripts/mosaic.py verify ../masked.png ../job.json ../clear.png
```

比较 `validation.center.mae` 和 `validation.mean.mae`，分别对应中心取色和整格平均的灰度误差。`match` 使用中心取色模型。若整格平均更吻合，请谨慎解读逐字结果。更多参数见[本地分析操作](references/analysis.md)。

## 适用边界与隐私

- 纯色遮挡、贴纸和完全覆盖的区域没有可供该方法比对的原始笔画。模糊、二次缩放、重度压缩和变宽混排也会降低可靠性。
- 只分析自己有权处理的图片。本地 Python 脚本只读文件，不上传截图。若图片不宜发送给在线服务，请直接使用命令行，避免把原图、参数或输出提交到公共仓库。

## 字体声明

本项目使用未经修改的 **OPPO Sans 4.0** 作为候选字体。Copyright 2024 Guangdong OPPO Mobile Telecommunications Corp., Ltd. 字体适用随附的 [OPPO Sans 字体许可协议](assets/OPPO%20Sans%204.0%20License%20Notice.txt)。
