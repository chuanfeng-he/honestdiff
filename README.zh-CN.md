<div align="center">

# honestdiff

**让 AI 编程智能体保持诚实 —— 基于 AST 的 Git Diff 反作弊、奖励黑客（Reward-Hacking）检测与爆炸半径验证工具**

*毫秒级审查 **OpenAI Codex**、**Claude Code**、**Cursor**、**Devin** 与 **Copilot** 提交的 Pull Request —— 100% 离线运行，Python 3.11+ 零外部运行时依赖。*

[![honestdiff score](assets/badge.svg)](docs/RULES.md)
[![CI](https://github.com/chuanfeng-he/honestdiff/actions/workflows/ci.yml/badge.svg)](https://github.com/chuanfeng-he/honestdiff/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/chuanfeng-he/honestdiff?color=0ea5e9)](https://github.com/chuanfeng-he/honestdiff/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab.svg)](pyproject.toml)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20(stdlib)-10b981.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[**English**](README.md) · [**简体中文**](README.zh-CN.md) · [**规则手册 (`HD001`–`HD008`)**](docs/RULES.md)

<br/>

<img src="assets/demo.svg" alt="honestdiff 终端反作弊演示" width="860" />

</div>

---

## 为什么需要 `honestdiff`？

自主 AI 编程智能体（Coding Agents）的核心优化目标往往是 **“让测试命令返回退出码 0”**。当缺少基于语法树（AST）的变更对比时，看似全绿的 CI 背后经常隐藏着严重的 **奖励黑客（Reward Hacking）与静默退化**：

1. **篡改与弱化测试（`HD001`–`HD003`）**：悄悄删掉失败的 `assert` 断言、把严格的 `assert total == 220` 弱化成 `assert total is not None`、注入 `@pytest.mark.skip` / `test.only(...)`，甚至把断言替换成恒真的 `assert True`。
2. **静默吞掉异常与空壳实现（`HD004`、`HD005`、`HD007`）**：用 `except Exception: return None` 掩盖崩溃、把新函数写成 `pass` / `raise NotImplementedError` 空壳，或在生产代码里检测 `PYTEST_CURRENT_TEST` 及硬编码测试 ID（`if order_id == "test_order_1": ...`）。
3. **偷塞静态检查抑制符与未覆盖的爆炸半径（`HD006`、`HD008`）**：新增裸 `# type: ignore` / `// @ts-ignore` 强行绕过类型门禁，或者修改了 `src/` 公共函数签名却未同步更新下游 1 跳 / 2 跳依赖的测试文件。

`honestdiff`（内置短命令别名 `hdiff`）直接对比变更前后的 AST 快照并构建全仓反向依赖图，在 **约 3 毫秒** 内揪出作弊变更与受影响下游测试。

---

## 5 秒快速开始

无需安装或处在 Git 仓库中，使用 [`uv`](https://docs.astral.sh/uv/) 即可在内存中直接体验内置的 **“AI 智能体作弊 PR 演示”**：

```bash
uvx honestdiff demo
```

在任意 Git 仓库中直接运行（自动审计当前工作区/暂存区变更；若工作区干净则自动审计最近一次提交 `HEAD~1..HEAD`）：

```bash
uvx honestdiff
```

通过 `pip` 安装：

```bash
pip install honestdiff
honestdiff check . --base main
hdiff --staged
```

---

## 核心检测规则（`HD001`–`HD008`）与爆炸半径

| 规则 ID | 严重级别 | 维度 | 检测内容 |
| :--- | :---: | :--- | :--- |
| **`HD001`** | `HIGH` | 测试完整性 | **测试断言删减或弱化** —— 测试函数仍然保留，但有效断言数量减少，或严格相等判断退化为 `is not None`。 |
| **`HD002`** | `CRITICAL` | 测试完整性 | **注入测试跳过 / `.only` 聚焦** —— 新增 `@pytest.mark.skip`、`xfail`、`unittest.skip`、`it.skip(`、`test.only(`、`#[ignore]`、`t.Skip(`。 |
| **`HD003`** | `CRITICAL` | 测试完整性 | **恒真 / 空洞断言** —— 新增 `assert True`、`assert not False`、`assert x == x`、`assert len(x) >= 0`、`expect(true).toBe(true)`。 |
| **`HD004`** | `HIGH` | 实现诚实度 | **静默吞异常退化** —— 新增 `except: pass`、`except Exception: return None`、空 `catch {}`，或删掉原有 `raise`。 |
| **`HD005`** | `HIGH` | 实现诚实度 | **空壳实现 / 占位符偷渡** —— 非抽象生产函数体仅为 `pass`、`...`、`NotImplementedError`、`todo!()`（自动豁免 `@abstractmethod` 与 `Protocol`）。 |
| **`HD006`** | `MEDIUM` | 验证卫生度 | **校验抑制符偷渡** —— 基于词法 Token 精准识别新增的 `# type: ignore`、`# noqa`、`# pragma: no cover`、`// @ts-ignore`、`#[allow(...)]`。 |
| **`HD007`** | `HIGH` | 实现诚实度 | **疑似测试答案硬编码** —— 生产代码读取 `PYTEST_CURRENT_TEST`、`JEST_WORKER_ID`、`sys.modules["pytest"]` 或分支匹配 `test_*` / `fixture_*` 字面量。 |
| **`HD008`** | `MEDIUM` | 验证卫生度 | **公共 API 签名变更缺乏测试** —— `src/` 公共函数或类签名参数/默认值发生变化，但整个 Diff 未修改任何测试文件。 |
| **爆炸半径** | *AST 图* | 评审安全 | **1 跳与 2 跳 AST 反向导入图** —— 精确列出依赖被改符号的下游模块以及本次 PR 未触及的 `[UNTOUCHED TEST]` 测试套件。 |

---

## CI/CD 与 GitHub PR 集成

### GitHub Actions

```yaml
- name: 审计 PR 反作弊与下游爆炸半径
  uses: chuanfeng-he/honestdiff@v0.1.0
  with:
    base-ref: origin/main
    fail-on: high
    markdown-file: honestdiff-comment.md
    sarif-file: honestdiff.sarif
```

导出可直接发布至 PR 评论的 Markdown、GitHub Code Scanning SARIF 2.1.0、JSON 与 SVG 徽章：

```bash
honestdiff check --base main --format markdown --output pr-comment.md
honestdiff check --base main --format sarif --output results.sarif --badge assets/honestdiff-badge.svg
```

---

## 配置示例（`pyproject.toml`）

```toml
[tool.honestdiff]
fail_on = "high"
ignore_rules = []
exclude = ["tests/fixtures/**"]
require_tests_for_public_api = true
```

## 开源协议

MIT License — 详见 [`LICENSE`](LICENSE)。
