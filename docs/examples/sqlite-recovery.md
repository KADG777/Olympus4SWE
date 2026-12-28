# SQLite 交付文档检查

本模板适用于明确要求提供 SQLite 备份与恢复说明的项目。交付方把下节放入 README 或指定的交接文档，替换其中的数据库文件名、数据目录和业务核验步骤。评审方在被测仓库外固定文档路径和源库路径。仅在该项目需要此项时将检查加入 LaunchCard。

## 交付示例

以下步骤需要 SQLite 3 命令行工具。在项目根目录操作。先停止服务，确认实际数据文件是 `data/app.sqlite`。如果更换过数据目录，请使用对应的真实路径。备份可能含有用户数据，切勿提交到版本库。

在私有临时目录下演练。以下示例要求 `recovery-demo` 尚不存在，创建失败或任一命令报错时立即停止。生产备份应另存到受控位置。

```bash
set -eu
umask 077
test -s data/app.sqlite
mkdir recovery-demo
sqlite3 -readonly data/app.sqlite ".backup 'recovery-demo/snapshot.sqlite'"
sqlite3 recovery-demo/restored.sqlite ".restore 'recovery-demo/snapshot.sqlite'"
sqlite3 -readonly recovery-demo/restored.sqlite "PRAGMA integrity_check;"
```

最后一条应只返回 `ok`。用独立实例指向恢复文件，核对备份前已记录的关键业务数据、数量和所有者，确认无误再决定是否切换。校验失败就保留原数据库和备份，停止演练实例，按原配置启动服务。

## 评审方接入

在 Olympus 仓库运行，产品路径指向干净的交付副本。示例只识别独立一行的 sqlite3 命令，参数为字面量相对路径。提交的是检查模板，检查器不会执行交付文档中的命令，也不会读取业务数据库。

```bash
uv run python -I tests/evals/recovery_docs.py --workspace /path/to/delivery --database data/app.sqlite --document README.md
```

也可以在评测进程中使用现有的工作流入口。通过 `extra_checks` 追加时保留原启动卡。要跨轮复用，在被测仓库外的启动卡中保留原检查并追加 `recovery_fast_check` 生成的条目。检查器和解释器都需来自评审方。

```python
from pathlib import Path

from olympus.harness.verification_runner import run_local_fast_checks
from tests.evals.recovery_docs import recovery_fast_check

report = run_local_fast_checks(
    Path("/path/to/delivery"),
    extra_checks=[recovery_fast_check("data/app.sqlite", "README.md")],
)
print(report.model_dump_json(indent=2))
```

退出码 0 表示文档模板匹配，1 表示指定文档缺失或命令链不完整，2 表示证据无法安全读取或需要人工复核。快速检查的布尔结果会把后两类都标为未通过，需查看 `exit_code` 和 `output_excerpt` 区分。其他合法工具或操作方式应人工核验。静态匹配不能证明真实数据已恢复，也不改变工作流的最终验收结论。
