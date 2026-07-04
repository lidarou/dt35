#ifndef APP_ADC_H
#define APP_ADC_H

#include <stdint.h>

#define ADC_CHANNEL_COUNT 4U

typedef struct
{
  uint16_t adc_raw[ADC_CHANNEL_COUNT];
  uint32_t adc_update_tick;
  uint8_t adc_ready;
} uart_info_t;

extern volatile uart_info_t uart_info;

void AdcTask_Run(void *argument);
void AdcData_GetSnapshot(uint16_t snapshot[ADC_CHANNEL_COUNT], uint8_t *ready);

#endif /* APP_ADC_H */
