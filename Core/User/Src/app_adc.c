#include "app_adc.h"

#include "FreeRTOS.h"
#include "task.h"
#include "adc.h"
#include "main.h"

#define ADC_SAMPLE_PERIOD_MS 100U
#define ADC_CONVERSION_TIMEOUT_MS 5U

volatile uart_info_t uart_info;

static uint16_t adc_dma_buffer[ADC_CHANNEL_COUNT];
static TaskHandle_t adc_task_handle;

void AdcTask_Run(void *argument)
{
  (void)argument;

  adc_task_handle = xTaskGetCurrentTaskHandle();

  TickType_t last_wake_tick = xTaskGetTickCount();
  const TickType_t sample_period_ticks = pdMS_TO_TICKS(ADC_SAMPLE_PERIOD_MS);

  for (;;)
  {
    (void)ulTaskNotifyTake(pdTRUE, 0U);

    if (HAL_ADC_Start_DMA(&hadc1, (uint32_t *)adc_dma_buffer, ADC_CHANNEL_COUNT) != HAL_OK)
    {
      Error_Handler();
    }

    if (ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(ADC_CONVERSION_TIMEOUT_MS)) > 0U)
    {
      taskENTER_CRITICAL();
      for (uint32_t i = 0U; i < ADC_CHANNEL_COUNT; i++)
      {
        uart_info.adc_raw[i] = adc_dma_buffer[i];
      }
      uart_info.adc_update_tick = (uint32_t)xTaskGetTickCount();
      uart_info.adc_ready = 1U;
      taskEXIT_CRITICAL();

      (void)HAL_ADC_Stop_DMA(&hadc1);
    }
    else
    {
      (void)HAL_ADC_Stop_DMA(&hadc1);
    }

    vTaskDelayUntil(&last_wake_tick, sample_period_ticks);
  }
}

void AdcData_GetSnapshot(uint16_t snapshot[ADC_CHANNEL_COUNT], uint8_t *ready)
{
  taskENTER_CRITICAL();
  for (uint32_t i = 0U; i < ADC_CHANNEL_COUNT; i++)
  {
    snapshot[i] = uart_info.adc_raw[i];
  }
  *ready = uart_info.adc_ready;
  taskEXIT_CRITICAL();
}

void HAL_ADC_ConvCpltCallback(ADC_HandleTypeDef *hadc)
{
  if ((hadc->Instance == ADC1) && (adc_task_handle != NULL))
  {
    BaseType_t higher_priority_task_woken = pdFALSE;

    vTaskNotifyGiveFromISR(adc_task_handle, &higher_priority_task_woken);
    portYIELD_FROM_ISR(higher_priority_task_woken);
  }
}
