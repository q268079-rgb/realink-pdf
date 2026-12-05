# realink-pdf

[![CI](https://github.com/q268079-rgb/realink-pdf/actions/workflows/ci.yml/badge.svg)](https://github.com/q268079-rgb/realink-pdf/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/q268079-rgb/realink-pdf)](https://github.com/q268079-rgb/realink-pdf/releases/latest)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**基于 OpenCV + Potrace + MakeMeAHanzi 的个人真笔迹识别与矢量手写排版工具（支持中文、数学公式、PDF 模板叠加与 AI Agent Skill）。**

[English README](README.md) · [Agent Skill (`SKILL.md`)](skills/realink-pdf/SKILL.md) · [更新日志](CHANGELOG.md) · [第三方开源声明](THIRD_PARTY_NOTICES.md)

![realink-pdf 纯矢量演示与 400% 局部放大对比](docs/assets/demo-vector-zoom.png)

---

## 为什么做 `realink-pdf`？

目前开源社区的类似工具主要分为两类，各有明显痛点：
- **公版字体手写模拟器**（如 `Handright`、`PDF_HandWrite`）：套用现成 `.ttf` 字体加随机扰动并输出位图——不是本人真笔迹、同字同形、打印放大发虚，也难以处理上下分数等理科公式。
- **拍照转 `.ttf` 工具**（如 `handwriting-pdf`、`draw-your-font`）：非常适合英文 26 字母，但对中文几千常用字不现实——不可能先手写 3500 个汉字才开始出第一页稿纸。

`realink-pdf` 提供了 **100% 本地离线、纯 CPU、MIT 协议** 的中文真笔迹闭环方案：

1. **中文「按需增量」真笔迹闭环（无需先写几千字）**  
   从几十个真字即可开工：文档中暂未收录的汉字会自动由基于 **MakeMeAHanzi** 笔画骨架与 **17 维个人笔锋回归模型** 的回退引擎兜底，同时自动输出一张**只包含本次缺字**的《笔迹补写表》。写完拍照跑一条 `realink extract`，即可把这些字永久升级为本人真实笔迹，同字支持多样本轮换。
2. **四角定位黑块自动透视矫正切字**  
   每张《笔迹补写表》四角印有高对比度同心定位方标并附带 `.sheet.json` 坐标描述。手机随手拍下后，OpenCV 自动检测角标、完成透视矫正与光照去阴影、精准切格并入库到与代码完全隔离的本地目录（`~/.realink-pdf/profiles/<name>`）。
3. **纯矢量三次贝塞尔曲线 PDF + 隐形可搜索文字层（零光栅图）**  
   支持调用可选外部 `potrace` CLI，也内置了 MIT 协议的 OpenCV 轮廓三次贝塞尔追踪器。输出 PDF 放大 400% 依然锐利无锯齿，打印效果清晰，且自带可复制搜索的隐形 UTF-8 文本层。
4. **中文微间距 + 理工科公式 + 原 PDF 模板叠加**  
   - `jieba` 分词词距（词内紧、词间松）、SDF 笔宽归一化、6 模式有机多项式微形变、自然行基线波动。
   - 支持 LaTeX 语法糖与原生标记：上下分数（`\frac{a}{b}` / `[[a|b]]`）、根号（`\sqrt{x}`）、求和号（`\sum_{i=1}^{n}`）、上下标、希腊字母、手绘 Markdown 数据表、红/灰/蓝横线稿纸、网格纸，以及**纯矢量叠加到现有 PDF 表单/报告模板**。
5. **开箱即用的 AI Agent Skill**  
   同仓内置 [`skills/realink-pdf/SKILL.md`](skills/realink-pdf/SKILL.md)，支持 **Antigravity、Codex、Claude Code、Gemini CLI** 直接调用本地 CLI 完成「理解内容 → 排版渲染 → 200 DPI QA 视觉验收 → 输出缺字补写表 → 拍照入库重排」全流程，无需闭源云端付费 API。

---

## 3 分钟快速上手

### 1. 安装

```bash
git clone https://github.com/q268079-rgb/realink-pdf.git
cd realink-pdf
pip install -e .
```

> 可选：安装系统 `potrace` CLI（`sudo apt install potrace` / `brew install potrace`）可启用 Potrace 矢量追踪；未安装时会自动无缝回退至内置 MIT OpenCV 三次贝塞尔矢量后端。

### 2. 下载开源笔画骨架数据（仅首次运行）

```bash
realink init-assets
```

按需下载 MakeMeAHanzi `graphics.txt` 到本地缓存 `~/.realink-pdf/assets/`（不占 Git 仓库体积）。加 `--with-font` 可同步缓存开源字体霞鹜文楷（LXGW WenKai，OFL 协议）。

### 3. 一键跑通离线隐私安全演示

```bash
realink demo -o demo_out
```

生成 `demo_out/demo_handwritten.pdf`、`demo_out/demo_supplement.pdf` 与 `demo_out/qa/demo-1.png`，并输出完整 QA 与 SHA-256 校验报告。

### 4. 渲染自己的 Markdown + 数学公式文档

```bash
realink render examples/math-notes.md -o out/notes.pdf \
  --profile me \
  --paper lined-red \
  --verify \
  --qa-dir out/qa
```

### 5. 缺字补写与自动拍照提取入库

打印自动生成的 `out/notes_supplement.pdf`，在浅灰框内自然写下缺字，确保四角黑色定位标完整清晰后拍照，执行：

```bash
realink extract \
  --photo photo.jpg \
  --meta out/notes_supplement.sheet.json \
  --profile me \
  --qa-contact out/qa/extracted.png
```

随后重新运行 `realink render`：真笔迹覆盖率立即提升，且当个人汉字样本达到 6 个以上时自动重拟合你的个人笔锋回归模型！

---

## 现有 PDF 模板叠加模式

无需把原空白模板转图片，直接将纯矢量手写内容叠加到已有 PDF 表单/报告模板的指定坐标区域：

```bash
realink overlay examples/template-overlay.json -o out/filled_form.pdf \
  --profile me \
  --verify \
  --qa-dir out/qa
```

坐标字段格式参考 [`examples/template-overlay.json`](examples/template-overlay.json)。

---

## 常用命令速查

| 命令 | 说明 |
| --- | --- |
| `realink init-assets [--with-font]` | 按需缓存 MakeMeAHanzi `graphics.txt`（可选下载霞鹜文楷开源字体） |
| `realink profile status\|fit [--profile NAME]` | 查看个人笔迹库统计信息，或手动重拟合个人笔画风格模型 |
| `realink sheet --chars "..." -o sheet.pdf` | 手动生成带四角定位标的 A4 笔迹采集/补写表及 `.sheet.json` |
| `realink extract --photo IMG --meta JSON` | 自动检测角标、透视矫正并切字入库，可选生成提取 QA 拼图 |
| `realink render INPUT.md -o OUT.pdf` | Markdown + 数学公式 + 表格 → 纯矢量稿纸 PDF + 自动补写表 |
| `realink overlay SPEC.json -o OUT.pdf` | 按 JSON 坐标将纯矢量笔迹叠加到现有 PDF 模板 |
| `realink verify OUT.pdf [--qa-dir DIR]` | 校验页幅、零光栅图、矢量路径数、可搜索文本层、200 DPI 预览图与 SHA-256 |
| `realink demo -o DIR` | 使用合成样例笔迹跑通全流程演示与 QA 验收 |

---

## 隐私保护与合规使用声明

- **本地隐私隔离**：个人真笔迹照片与字库默认存放在仓库外部的 `~/.realink-pdf/profiles/<name>`，并在 `.gitignore` 中默认屏蔽。切勿将个人手写照片、私人文档或商业专有字体提交到公开仓库。
- **合规说明**：本项目定位于个人真实手写笔迹的数字化存档、数学/中文笔记矢量排版与个性化稿纸制作工具。使用者应自觉遵守所在学校、机构的相关学术规范与使用规定。

## 开源协议

MIT License，详见 [`LICENSE`](LICENSE) 与 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
