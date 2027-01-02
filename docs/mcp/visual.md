# 64 个视口的视觉验收

最终采集退出 0。交接包 compare.py 退出 1，**21 张像素达标，43 张失败**。正式部署需通过基准与行为双验。结果可按 [逐页实拍与标色图](evidence/visual-table.md)、[签收 CSV](acceptance.csv)、[最终报告 JSON](evidence/diff/report.json)、[拍摄回执](evidence/actual/capture.json) 四种方式查阅。图片由浏览器截图生成。差异图只存放在交付证据目录。

| 轮次 | 采集退出 | 比对退出 | 像素通过 | 超标 | 修改与证据 |
|---|---:|---:|---:|---:|---|
| 1 | 0 | 1 | 20 | 44 | [首次原始实拍和比对](evidence/first.zip)，按当前主线叠加工作台 |
| 2 | 0 | 1 | 20 | 44 | [二次全量](evidence/second.zip)，修复 R04/R06 控件高度、A21 来源重复和 D06 弹窗焦点 |
| 3 | 0 | 1 | 21 | 43 | [三次全量](evidence/third.zip)，A17 窄屏、D05 恢复表格滚动位置，A22 对象可跳转 |
| 4 | 0 | 1 | 21 | 43 | [实拍](evidence/actual) · [差异图](evidence/diff)，调整审批菜单图形、去掉单页审计翻页、搜索后移开输入焦点。代码 7c487d0 |

## 逐项未通过

- 1440 视口 33 张，A01、A02、A03、A04、A05、A07、A08、A09、A10、A11、A12、A13、A15、A16、A17、A18、A21、A22、A23、A24、D01、D02、D03、D04、D05、D06、D09、D10、D15、R01、R02、R04、R06。
- 390 视口 10 张，A01、A02、A11、A15、A16、D01、D02、D04、D05、D09。
- 每张超标都保留原数值和红色位置。RGB 最大差 >24 即计入，整图须 ≤0.5% 且每块 96×96 须 ≤5%。通过行仍须交互复核。正式入口前缀与演示入口路由分列于表内。

## 逐图诊断与冲突

Linux Chromium 133.0.6943.16，DPR 1、zh-CN、Asia/Shanghai，视口与整页选项取自交接清单。实测冻结时间见适配器 NOW。保留 [输入摘要](evidence/manifest.txt)、[复核](evidence/inputs.txt)、[字体配置](evidence/fontconfig.xml) 与 [字体摘要](evidence/fonts.sha256)。本机字体目录含 /tmp/inter41/extras/ttf。未掌握参考机完整字体及排版配置。原型重渲结果只用于定位，正式验收始终读交接包原图。

1. 用同一浏览器和字体离线重渲交接包的 HTML，然后也对交接 PNG 运行 compare.py。其失败集合与实现相同。[重渲独立报告](evidence/prototype.json) · [辅助图与差异](evidence/prototype.zip)
2. 对真实组件与该环境下的原型重渲分别逐像素比较，64 张尺寸对应。其中 63 张没有任何像素超过单通道 24，D15-1440.png 为 281 个。原始参考图下的全局和局部差仍按原表逐项判失败。环境可能影响中英数字字宽、文本起点和后续列换行，原因尚无法唯一归结为字体或浏览器。[逐图同机诊断](evidence/geometry.json)
3. D15 的原型页头显示“已启用”，弹窗同时显示“服务已停用”。实现按停服接口显示橙色已停用并阻断授权，差异集中在页头。此项需产品和安全负责人确认，批准记录为空。[实际页面](evidence/actual/D15-1440.png) · [红色标记](evidence/diff/D15-1440.png)
4. S01 测试故意挂起读取。浏览器关闭时 Playwright 打印未完成拦截任务提示。该轮 64 张采集齐全且截图脚本退出 0。以上记录保留此告警。[采集日志](evidence/take4.log.txt) · [比较日志](evidence/take4.diff.txt)
5. 已审主线主操作仍可在原控制台执行，R、A05 和 A19–A22 涉及真实管理动作和主控详情跳转，需原负责人逐项签核。使用 [原始路由](evidence/mainline)、[正式入口](evidence/build) 与 [真实服务联测页面](evidence/live) 独立核查。固定图包含身份选择与演示授权，正式构建走 IdP。D03、S04 外部凭据与登录成功需另核。

## 复现

输入保持只读，结果目录应位于包外，且首次创建。运行 `make install` 后将 frontend 的源码与 visual 测试宿主放在支持文件监听的本机 Linux 目录，使用同锁依赖。正式取图时 /tmp/visual-app 的企业源码和宿主与工作区递归 diff 为空。取图仅有浏览器接口夹具和真实组件。开发宿主在 4176，生产 preview 在 4178。使用独立 Playwright 与 Pillow、NumPy 环境。原始工具与参考图保留在交接包。

```sh
export FONTCONFIG_FILE=/tmp/font-1.conf
# 按 fontconfig.xml 中路径安装同版字体并核对文件摘要
(cd "$HANDOFF" && sha256sum -c SHA256SUMS)
python "$HANDOFF/capture.py" http://127.0.0.1:4176 "$PWD/tests/visual/adapter.py" "$OUT/actual"
python "$HANDOFF/compare.py" "$OUT/actual" "$OUT/diff"
python tests/visual/release.py http://127.0.0.1:4178 "$HANDOFF" "$OUT/build"
```

诊断原型可单独运行 tests/visual/diagnostic.py，参数为只读包与空输出位置。保留初次和复测版本，禁用截图更新路径。真实组件适配器只接收交接采集程序剔除原型指令后的清单。脚本验证每个菜单、角色、错误状态等指定的前置动作。全部写入流程的逐按钮真实联测状态见 [测试报告](acceptance.md)。
