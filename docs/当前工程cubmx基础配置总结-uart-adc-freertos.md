zaza# adc4 基础配置总结 - UART / ADC / FreeRTOS

本文记录 `adc4` 工程当前 CubeMX 生成配置，分为 UART、ADC、FreeRTOS 三部分。

## 1. UART 配置

```text
外设                    = USART1
模式                    = Asynchronous
TX 引脚                 = PA9
RX 引脚                 = PA10
波特率                  = 115200
字长                    = 8 Bits
校验                    = None
停止位                  = 1
数据方向                = Transmit and Receive
硬件流控                = Disable
过采样                  = 16 Samples
```

UART TX DMA：

```text
DMA Request             = USART1_TX
DMA Instance            = DMA2_Stream7
DMA Channel             = DMA_CHANNEL_4
Direction               = Memory to Peripheral
Mode                    = Normal
Peripheral Increment    = Disable
Memory Increment        = Enable
Peripheral Data Width   = Byte
Memory Data Width       = Byte
FIFO Mode               = Disable
Priority                = Low
```

UART 中断：

```text
USART1_IRQn             = Enable
USART1 IRQ Priority     = 5
USART1 TX DMA IRQ       = DMA2_Stream7_IRQn
USART1 TX DMA Priority  = 5
```

UART 当前模式：

```text
发送                    = TX DMA
接收                    = RX Interrupt
RX DMA                  = Disable
```

## 2. ADC 配置

```text
外设                    = ADC1
ADC 时钟                = PCLK2 / 4
ADC Clock               = 21 MHz
分辨率                  = 12-bit
数据对齐                = Right alignment
扫描模式                = Enable
连续转换                = Enable
不连续转换              = Disable
外部触发                = Software Start
转换数量                = 4
DMA Continuous Requests = Enable
EOC Selection           = End of sequence of conversion
```

ADC Regular Rank：

```text
Rank 1                  = ADC1_IN10 / PC0
Rank 2                  = ADC1_IN11 / PC1
Rank 3                  = ADC1_IN12 / PC2
Rank 4                  = ADC1_IN13 / PC3
```

ADC 采样时间：

```text
Rank 1 Sampling Time    = 144 cycles
Rank 2 Sampling Time    = 144 cycles
Rank 3 Sampling Time    = 144 cycles
Rank 4 Sampling Time    = 144 cycles
```

ADC GPIO：

```text
PC0                     = Analog / No Pull
PC1                     = Analog / No Pull
PC2                     = Analog / No Pull
PC3                     = Analog / No Pull
```

ADC DMA：

```text
DMA Request             = ADC1
DMA Instance            = DMA2_Stream0
DMA Channel             = DMA_CHANNEL_0
Direction               = Peripheral to Memory
Mode                    = Circular
Peripheral Increment    = Disable
Memory Increment        = Enable
Peripheral Data Width   = Half Word
Memory Data Width       = Half Word
FIFO Mode               = Disable
Priority                = Low
```

ADC 中断：

```text
ADC Global Interrupt    = Disable
ADC DMA IRQ             = DMA2_Stream0_IRQn
ADC DMA IRQ Priority    = 5
```

ADC 当前模式：

```text
ADC1 四通道连续扫描
DMA 循环搬运 4 路采样结果
一轮 4 个 Rank 完成后产生 sequence complete
```

## 3. FreeRTOS 配置

```text
RTOS Interface          = CMSIS-RTOS V2
Memory Management       = heap_4
TOTAL_HEAP_SIZE         = 16384 bytes
USE_PREEMPTION          = Enable
TICK_RATE_HZ            = 1000
```

HAL Timebase：

```text
HAL Timebase Source     = TIM6
SysTick                 = FreeRTOS tick
TIM6_DAC_IRQn           = Enable
TIM6_DAC IRQ Priority   = 15
```

任务配置：

```text
Task Name               = adcTask
Entry Function          = StartAdcTask
Priority                = osPriorityNormal
Stack Size              = 512 words / 2048 bytes
Allocation              = Dynamic
```

```text
Task Name               = emptyTask
Entry Function          = StartEmptyTask
Priority                = osPriorityLow
Stack Size              = 256 words / 1024 bytes
Allocation              = Dynamic
```

FreeRTOS 中断优先级：

```text
NVIC Priority Group     = NVIC_PRIORITYGROUP_4
MAX_SYSCALL_PRIORITY    = 5
ADC DMA IRQ Priority    = 5
USART1 IRQ Priority     = 5
USART1 TX DMA Priority  = 5
```

FreeRTOS 当前模式：

```text
TIM6 用作 HAL timebase
SysTick 用作 FreeRTOS 系统节拍
adcTask 用于后续 ADC 数据处理
emptyTask 作为空任务框架
```
