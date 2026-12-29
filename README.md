# 菇智未来 · 金针菇智能种植管理系统

平台把菌房、种植批次、设备采样和生产记录关联起来。电脑端与手机端共用 Python API，工作人员可以查看环境变化、处理告警、复核病害事件并生成报告。没有设备时可以用演示批次练习操作。

**当前状态**　软件待验收。已在本机独立数据库启动，电脑端和 H5 可访问。演示采样与合成病害样本仅供演示。已知测试失败和停机问题见[软件验收记录](software/README.md#验证与缺项)。

**负责人及备用负责人**　待项目负责人指定。软件提交人 @catcanmiao，软件、硬件维护负责人待公司确认。

**飞书项目页**　待负责人补项目专属链接。四岗分工、比赛材料和大文件由负责人在飞书维护。

**比赛版本与硬件版本**　软件来源为原工作区提交 `8fa84fc` 及三个移动端启动文件。比赛定版、板卡版本及白玉菇专项验收待确认。

## 资料目录

| 目录 | 内容 | 交付状态 |
| --- | --- | --- |
| [software](software) | 后端、电脑端、移动端、AI、测试和部署工具 | 已整理，见[安装与验证](software/README.md) |
| [firmware](firmware) | 主控程序、编译烧录、设备协议 | 待嵌入式负责人提供 |
| [hardware](hardware) | PCB、原理图、物料和接线 | 待硬件负责人提供 |

## 环境、安装与启动

Windows x64，在 `software` 目录打开 CMD，运行 `scripts\setup.cmd -SkipEmbedding`。部署完成后按[本机启动说明](software/README.md#安装和本机启动)关闭不需要的摄像头入口，再启动服务。健康检查应显示数据库 ready。首次部署需要联网。

## 软件与硬件如何连接

控制器通过 HTTP 或 MQTT 上报温湿度、CO₂ 和光照，接收命令并按命令编号回执。摄像头单独上传 JPEG。接入前由双方核对设备编号、凭据、网络范围和指令支持情况，详见[接口约定](software/docs/hardware-api.md)。

## 已验证情况与常见问题

2026-12-29 在 Windows 本机完成前端构建、独立 MySQL 初始化和两端访问检查。若页面无法打开，先检查服务是否启动，再查看 `software/runtime/logs`。真实执行器动作、病害精度、App 真机和接收人复现仍待验收。

## 文件与来源

依赖版本见 [Python 锁文件](software/uv.lock)、[电脑端锁文件](software/desktop/package-lock.json)和[移动端锁文件](software/mobile/package-lock.json)。模型、数据和第三方授权范围见[软件说明](software/README.md#模型和数据)。PPT、逐字稿、视频、数据库和模型权重均未随源码提交。

[员工提交指南](https://github.com/QifaEduTech/qifa-rd-governance/blob/main/competition-guide.md) · [组织案例](https://github.com/QifaEduTech/lab-competition-iot-example)
