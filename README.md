## 工程内容
本工程是使用队中通用主板（Main_board）写的 dt35驱动

## 工程目录
```text
+---cmake               #cubemx自生成
+---Core                #cubemx自生成
|   +---Inc             #cubemx自生成
|   +---Src             #cubemx自生成
|   \---User            #业务逻辑部分
|       +---Inc
|       \---Src
+---docs                #业务文档记录
|   \---原材料
+---Drivers             #cubemx自生成
+---Middlewares         #cubemx自生成
\---tools               #业务工具
    +---cmd             #命令行工具，多为调用scritps中的python脚本
    +---scripts         #python工具脚本
```

## 使用芯片与配置
使用的是`STM32F407`芯片
- uart1
- 4路adc

具体配置在`/docs/当前工程cubmx基础配置总结-uart-adc-freertos.md`文件中


## 当前固件快速使用流程
1. 通过 uart1 连接串口，默认输出为实际距离数据单位为m
``` 默认输出内容
raw:1234,1250,1188,1302
```

2. uart_set k+b标定命令
只有标定后，dis才能正常输出真实距离
当前 UART1 支持通过 `set` 命令修改某一路 DT35 的 `k` 和 `b`，范围是通道 `0..3`。
用法：
- `set 0`
板子回复：

```text
set ch0
input k(cm/raw):
```
- 然后你发送 `k` 值
板子回复：
```text
input b(cm):
```
- 然后你发送 `b` 值：
板子回复：
```text
set ok
```
- 完整流程示例
```text
set 0
0.107893854
3.12523208
```

3. 3中数据格式+uart切换命令
- 发送 `raw/r/n` ,输出原始adc数据
```
raw:1234,1250,1188,1302
```
- 发送 `dis/r/n` ,输出处理后距离数据
```
dis:0.532,0.615,0.487,0.701m
```
- 发送 `vol/r/n` ,输出adc对应电压数据
```
vol:0.994,1.008,0.958,1.049V
```
## tools介绍
个人使用时自行调用scripts中的python脚本，cmd中命令不适配所有电脑

## 待更新逻辑
1. k和b存在flash中

