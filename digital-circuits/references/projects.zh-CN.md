# 工程打包和外设测试

用 `package --suite suite.json --suite-report extracted.json` 在 ZIP 发布前对实际解压出的图纸重跑测试。清单必须包含入口图，图纸和预期文件的路径规则见[解压重验](evidence.zh-CN.md)。

## 检查提交文件名和内容

若作业要求 `lab.zip` 根目录只能有两张图，保存下面的 `submission.json`。`archive_pattern` 是匹配完整文件名的正则表达式，`required` 为必交文件，`allowed` 是允许的额外文件。

```json
{"archive_pattern":"lab\\.zip","required":["main.dig","half.dig"],"allowed":[]}
```

执行 `python scripts/digital_project.py check-submission lab.zip --contract submission.json`。再查看解压重验报告中的输入组合数和每个输出的断言数。`--expect-tests 1` 只要求有一个通过的测试用例，一份含八条输入向量的文本表也只算一个用例。

[English](projects.md)

## 检查和打包工程

```sh
python scripts/digital_project.py inspect main.dig --jar Digital.jar --out project.json
python scripts/digital_project.py verify main.dig --jar Digital.jar --local-project
python scripts/digital_project.py package main.dig --jar Digital.jar --out delivery.zip --include tests.txt
```

把主文件放在工程根目录。子图路径以 Digital 实际从工程库加载的文件为准，也支持子目录。检查快照保存子图的路径和接口，并在 `assets` 记录 External File 元件的 HDL、启用了自动重载的 ROM 数据、SHA-256 与引用位置。嵌在 ROM 元件里的数据随电路保存，关闭自动重载后，上次导入的路径只用作记录。

缺失、重名而无法确定和指向工程外的资源会出现在 `unresolved_assets`。本地工程检查和打包遇到这些记录会报错。给仍在使用的资源填写工程相对路径。用 `verify --baseline` 检查文件变化并定位使用它们的元件。打出的 ZIP 保留目录结构，且会在新目录解压、重新打开主图，再核对依赖路径及指纹。

外部测试表、HDL 的额外 include 文件等可重复用 `--include` 加入 ZIP。打包验收检查文件能否找到，电路行为需在解压目录运行功能测试。HDL 仿真器及其库、include 配置仍由相应仿真环境提供。

依赖扫描也覆盖主图设置里的启动程序和 ROM Manager 的外部镜像。使用 Digital 安装目录里的器件库时，ZIP 会加入 `digital-library.json`，记录所需库文件和 Digital.jar 的指纹。解压后可用 `--local-project` 核对本机库与清单。

需要接收者单独打开并启动每张图时，给打包命令加上 `--preflight-sheets`（JDK 11+）。工具会以每张图所在目录为库根目录，为解压出的每个 `.dig` 独立建立原生模型，包括通过 `--include` 加入的附图。检查失败会列出对应文件，全部通过后才生成 ZIP。可同时用 `--startup-test boot.json` 检查主图的运行结果。MCP 对应参数为 `package.preflight_sheets`。

## 测试键盘、RAM 和屏幕

```sh
python scripts/digital_project.py verify main.dig --jar Digital.jar --peripherals scenario.json
```

需要完整的 JDK 11 或更新版本。每个场景从新的 Digital 仿真模型开始。使用 Digital 元件上的精确标签。`clock` 可指定 Clock 元件或一位输入，省略时使用唯一的 Digital Clock。一个 `tick` 依次拉高、稳定、拉低、再稳定。

```json
{
  "keyboard": "Keys",
  "clock": "clock",
  "screen": {"label": "Display", "width": 4, "height": 2},
  "cases": [
    {
      "name": "采集一个字符",
      "steps": [
        {"keys": "A", "inputs": {"enable": 0}, "ticks": 2, "consumed": 0},
        {"inputs": {"enable": 1}, "ticks": 1, "consumed": 1, "ram": {"Buffer": {"0": 65}}},
        {"ticks": 8, "pixels": [[1, 0, 0, 0], [0, 0, 0, 0]]}
      ]
    }
  ]
}
```

每一步可以先追加按键、设置顶层输入和推进时钟，再检查结果。`keys` 接受字符串或非零的 16 位字符码数组，后续步骤也可追加按键。`consumed` 是当前场景从队列实际读取的累计数量。

`ram` 按 RAM 标签和十进制地址校验数据。`pixels` 按行填写 `GraphicCard` 的像素值，可通过 `screen.base` 指定起始显存地址。用 `screen_zero` 列出 `{"start": 8, "count": 8}` 这样的范围，可以检查备用显存是否保持为零。预期值应来自独立参考或任务要求。

按场景选择需要的元件和断言。失败时会显示场景、步骤、实际值和预期值，同时指出是按键数量、RAM 地址还是像素坐标。外设场景与普通 Digital 测试分开计数。

处理器场景可指定 `"program":{"file":"image.hex","big_endian":false}`，加载到 Digital 已标记的程序存储器。未指定场景镜像时，仿真会读主图启用的启动程序。每步可用 `"signals":{"PC":12}` 检查探针或端口，也可以用 `"until":{"signal":"done","value":1}` 在最多 `ticks` 拍内等待条件。停止条件在第一拍前和每个完整周期后检查，整条线路的高阻期望值可写为 `"z"`。

在场景文件顶层的 `trace` 列出信号名，命令加 `--trace-out trace.json`。工具保存每个场景最近 64 条记录，包括输入更新、上升沿和下降沿。断言失败时也能读取已采集的记录。
