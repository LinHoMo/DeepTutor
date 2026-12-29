# DeepTutor 个人学习版

本目录（`Desktop\DeepTutor`）是个人学习版的唯一源码与运行目录。它以官方 DeepTutor v1.8.0 正式版（提交 `79e90e92`，即 `dev` 发布基线）为基线，在源码层面合并了本地学习功能，版本标识为 `1.8.0.dev0+linhomo`。

界面支持中英文，学习首页（`/learning`）把待办、错题、复习、数学一、英语一和原书续读集中在一个工作区。可以按学科整理书籍和阅读资料组，在原版 PDF 上查页和精读，也可以使用本地语音转写。

- 按部署说明安装依赖并启动服务，不再使用 1.7.7 的安装包补丁方式。[本地部署](local-deployment.md)
- 书籍按学科归档，阅读资料组对应具体专题。学习记录支持新建分类、批量移动和按时间查看。[学习资料规范](study-workflow.md)
- 本地学习材料由使用者自行导入。数学一练习题为原创单选题，匹配本地书架后可回到原书对应页。英语课从本机课程目录按需读取。

本项目基于 HKUDS/DeepTutor 修改。上游提供核心服务和网页，个人版维护源码中的学习页面与接口、语音/向量侧边服务、导入与精读工具。FunnelRead 的许可随组件分发。[DeepTutor](https://github.com/HKUDS/DeepTutor) · [Apache 2.0](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md) · [FunnelRead](tools/close_reading/LICENSE)
