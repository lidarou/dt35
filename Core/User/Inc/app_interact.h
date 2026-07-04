#ifndef APP_INTERACT_H
#define APP_INTERACT_H

#include <stdint.h>
#include "app_adc.h"

typedef enum
{
  APP_INTERACT_MODE_RAW = 0,
  APP_INTERACT_MODE_DISTANCE,
  APP_INTERACT_MODE_VOLTAGE
} app_interact_mode_t;

typedef struct
{
  float k_cm_per_raw;
  float b_cm;
} app_interact_calibration_t;

typedef struct
{
  uint16_t raw[ADC_CHANNEL_COUNT];
  float vol[ADC_CHANNEL_COUNT];
  float dis_m[ADC_CHANNEL_COUNT];
} app_interact_output_t;

typedef struct
{
  app_interact_mode_t mode;
  app_interact_output_t output;
  app_interact_calibration_t calibration[ADC_CHANNEL_COUNT];
  uint32_t uart_rx_drop_count;
  uint32_t uart_tx_error_count;
  uint8_t adc_ready;
} app_interact_t;

extern app_interact_t app_interact;

void InteractTask_Run(void *argument);

#endif /* APP_INTERACT_H */
