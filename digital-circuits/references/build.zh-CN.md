# 按元件和端口生成电路

属性名区分大小写，例如应使用 `Bits`。`catalog` 提供原生类型、范围和枚举。遇到当前无法直接生成的复杂属性，保留原图配置。`--interface`、`--optimize-layout`、`--report` 见[接口约束与布局选择](evidence.zh-CN.md)。

[English and JSON example](build.md)

使用完整的 JDK 11 或更新版本。在 Skill 目录运行，或填写脚本的绝对路径。

```sh
python scripts/digital_project.py catalog Sub --jar Digital.jar
python scripts/digital_project.py build design.json --out new-project --jar Digital.jar
python scripts/digital_project.py verify new-project/main.dig --preflight --tests expected.txt --jar Digital.jar
```

- `catalog` 不指定类型时列出原生元件。指定类型时列出 Digital 的属性键、类型、默认引脚和基础默认值，可用 `--out` 写入 JSON。选择器、分线器等元件配置后的真实引脚由 `build` 再读一次。
- JSON 以 `main` 指定入口文件，以 `sheets` 列出主图与子图。每张图的 `components` 按实例名列出元件类型和可选属性。`nets` 以 `实例名.引脚名` 描述接线。把未使用引脚放入 `open`，用 `allowed_types` 表示该图允许使用的元件类型。
- 生成子图后，主图中的元件类型写对应文件名，使用子图声明的输入、输出名。用 20 的整数倍坐标 `at` 固定指定元件，其余元件按信号流排列，并为固定元件的引脚出线留出空间。特殊引脚可在网络端点上提供 `exit`。
- 列内自动摆放的元件按前向点对点网络的引脚位置排列。外部端口保留声明顺序，固定元件保留 `at` 坐标。
- 布线时会按照 Digital 渲染的边界为标签避让导线和分支点。密集图上的空间有限，可导出 SVG 检查。
- 生成时自动回读网表和创建仿真模型。已有电路在没有功能用例时也能单独跑 `preflight`。它检查原生模型构建以及已知普通驱动冲突。按应用场景另测三态使能、双向总线和电路功能。

改已有主图时继续使用增量布线。候选图有新文件名时，在验收计划里用候选图文件名作为对应的键。
