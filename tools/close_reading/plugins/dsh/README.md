# dsh-funnelread

DSH 通过 `src/index.js` 注册 [10 个精读工具](docs/DETAIL.md)、技能和系统提示。插件直接使用 DeepTutor 的 `tools/close_reading/funnelread` 和 `tools/close_reading/skills/funnelread`，CLI 与插件共享同一份代码和协议。

在 DSH 中以 `link:` 方式链接本目录的绝对路径。运行时先查找 `DSH_PYTHON` 指定的解释器，再查 DeepTutor 的 `.venv`，最后使用系统 Python。需要 Python 3.10+ 和 Node.js 22+。项目与书籍路径请传绝对路径。

在本目录运行以下自检。测试用临时目录中的样例验证工具注册、技能读取、门禁、问答和报告生成。

```bash
node scripts/build.mjs --check
node scripts/selftest.mjs
```

`npm run check` 会依次执行上述两步。`build` 只检查共享源文件。安装依赖、PDF 处理和命令行用法见 [工具说明](../../README.md)。许可见 [MIT](../../LICENSE)。
