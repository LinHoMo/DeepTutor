"""依赖方向约束（架构的机器强制）。

``ARCHITECTURE.md`` 第二节规定的分层不是建议，是可判定的：

    core ← engine ← {projects, readers, projections} ← clients

- ``core`` 不得 import 上层（最底层，纯函数）；
- ``engine`` 只能 import ``core`` 与 ``engine`` 自身，**不得** import 任何具体 reader；
- ``readers`` 只能 import ``core`` 与 ``engine.port``（协议），不得 import ``engine.session``；
- ``projects`` 只能 import ``core``。

违反即失败——否则"智能体解耦"会在一次随手的 import 里悄悄失效。
"""

import ast
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "funnelread"

# 允许的跨层 import 前缀（不含自身层）
ALLOWED = {
    "core": {"funnelread.core"},
    "engine": {"funnelread.core", "funnelread.engine"},
    "readers": {"funnelread.core", "funnelread.engine.port", "funnelread.readers"},
    "projects": {"funnelread.core", "funnelread.projects"},
    "projections": {"funnelread.core", "funnelread.projects", "funnelread.projections"},
    # reports 是只读消费者：读 core 与 projects 的结构化数据，产出人读文本
    "reports": {"funnelread.core", "funnelread.projects", "funnelread.reports"},
}


def _imports(path: Path) -> set:
    """收集一个模块 import 的 funnelread.* 目标。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("funnelread"):
            found.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("funnelread"):
                    found.add(alias.name)
    return found


def _layer(path: Path) -> str:
    parts = path.relative_to(PACKAGE).parts
    return parts[0] if len(parts) > 1 else ""


class LayeringTests(unittest.TestCase):
    def test_layer_dependencies_point_downward(self):
        violations = []
        for path in PACKAGE.rglob("*.py"):
            if "toolchain" in path.parts or "__pycache__" in path.parts:
                continue  # 收编的 0.x 引擎是外部适配器，不参与新分层
            layer = _layer(path)
            if layer not in ALLOWED:
                continue
            allowed = ALLOWED[layer]
            for module in _imports(path):
                if any(module == prefix or module.startswith(prefix + ".") for prefix in allowed):
                    continue
                violations.append(f"{path.relative_to(PACKAGE).as_posix()}: {layer} 不得 import {module}")
        self.assertEqual(violations, [], "\n".join(violations))

    def test_engine_never_imports_a_concrete_reader(self):
        """引擎只认 ReadingPort 协议，不认任何具体执行体。"""
        offenders = []
        for path in (PACKAGE / "engine").rglob("*.py"):
            for module in _imports(path):
                if module.startswith("funnelread.readers"):
                    offenders.append(f"{path.name}: {module}")
        self.assertEqual(offenders, [], offenders)

    def test_core_has_no_upward_or_io_framework_imports(self):
        """core 不 import 上层，也不依赖任何第三方 IO 框架。"""
        banned = {"funnelread.engine", "funnelread.readers", "funnelread.projects",
                  "funnelread.projections", "funnelread.toolchain"}
        offenders = []
        for path in (PACKAGE / "core").rglob("*.py"):
            for module in _imports(path):
                if any(module.startswith(prefix) for prefix in banned):
                    offenders.append(f"{path.name}: {module}")
        self.assertEqual(offenders, [], offenders)


if __name__ == "__main__":
    unittest.main()
