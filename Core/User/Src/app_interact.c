#include "app_interact.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "FreeRTOS.h"
#include "queue.h"
#include "task.h"
#include "app_adc.h"
#include "main.h"
#include "usart.h"

#define INTERACT_TX_PERIOD_MS 100U
#define INTERACT_CMD_BUFFER_SIZE 32U
#define UART_RX_QUEUE_LENGTH 64U
#define UART_TX_TIMEOUT_MS 20U
#define ADC_REFERENCE_VOLTAGE 3.3f
#define ADC_MAX_RAW_VALUE 4095.0f
#define CM_TO_METER 0.01f

typedef enum
{
  INTERACT_INPUT_COMMAND = 0,
  INTERACT_INPUT_K,
  INTERACT_INPUT_B
} interact_input_state_t;

static QueueHandle_t uart_rx_queue;
static uint8_t uart_rx_it_byte;
static uint32_t selected_calibration_channel;

app_interact_t app_interact = {
  .mode = APP_INTERACT_MODE_DISTANCE,
  .calibration = {
    {.k_cm_per_raw = 0.107893854f, .b_cm = 3.12523208f},
    {.k_cm_per_raw = 0.0972890709f, .b_cm = 3.99480249f},
    {.k_cm_per_raw = 0.113970694f, .b_cm = 9.70155257f},
    {.k_cm_per_raw = 0.107519427f, .b_cm = 9.28083194f},
  },
};

static void Interact_ProcessRxByte(uint8_t rx_byte, char *line, uint32_t *line_len, app_interact_mode_t *mode, interact_input_state_t *input_state);
static void Interact_HandleLine(char *line, app_interact_mode_t *mode, interact_input_state_t *input_state);
static void Interact_SendRaw(void);
static void Interact_SendDistance(void);
static void Interact_SendVoltage(void);
static void Interact_SendText(const char *text);
static void Interact_SendBuffer(const uint8_t *data, uint16_t length);
static void Interact_UpdateOutputs(void);
static float Interact_RawToVoltage(uint16_t raw);
static float Interact_RawToDistance(uint16_t raw, uint32_t channel);
static uint8_t Interact_ParseSetChannel(const char *line, uint32_t *channel);
static uint8_t Interact_AppendText(char *buffer, size_t buffer_size, size_t *offset, const char *text);
static uint8_t Interact_AppendFixed3(char *buffer, size_t buffer_size, size_t *offset, float value);

void InteractTask_Run(void *argument)
{
  (void)argument;

  interact_input_state_t input_state = INTERACT_INPUT_COMMAND;
  char line[INTERACT_CMD_BUFFER_SIZE];
  uint32_t line_len = 0U;
  TickType_t last_tx_tick = xTaskGetTickCount();
  const TickType_t tx_period_ticks = pdMS_TO_TICKS(INTERACT_TX_PERIOD_MS);
  uint8_t rx_byte;

  uart_rx_queue = xQueueCreate(UART_RX_QUEUE_LENGTH, sizeof(uint8_t));
  if (uart_rx_queue == NULL)
  {
    Error_Handler();
  }

  if (HAL_UART_Receive_IT(&huart1, &uart_rx_it_byte, 1U) != HAL_OK)
  {
    Error_Handler();
  }

  Interact_SendText("mode dis\r\n");

  for (;;)
  {
    TickType_t wait_ticks = portMAX_DELAY;

    if (input_state == INTERACT_INPUT_COMMAND)
    {
      TickType_t now = xTaskGetTickCount();
      TickType_t elapsed = now - last_tx_tick;
      wait_ticks = (elapsed >= tx_period_ticks) ? 0U : (tx_period_ticks - elapsed);
    }

    if (xQueueReceive(uart_rx_queue, &rx_byte, wait_ticks) == pdPASS)
    {
      do
      {
        Interact_ProcessRxByte(rx_byte, line, &line_len, &app_interact.mode, &input_state);
      } while (xQueueReceive(uart_rx_queue, &rx_byte, 0U) == pdPASS);
    }

    if (input_state == INTERACT_INPUT_COMMAND)
    {
      TickType_t now = xTaskGetTickCount();
      if ((now - last_tx_tick) >= tx_period_ticks)
      {
        last_tx_tick = now;
        if (app_interact.mode == APP_INTERACT_MODE_RAW)
        {
          Interact_SendRaw();
        }
        else if (app_interact.mode == APP_INTERACT_MODE_DISTANCE)
        {
          Interact_SendDistance();
        }
        else
        {
          Interact_SendVoltage();
        }
      }
    }
  }
}

void HAL_UART_RxCpltCallback(UART_HandleTypeDef *huart)
{
  if (huart->Instance == USART1)
  {
    BaseType_t higher_priority_task_woken = pdFALSE;

    if (uart_rx_queue != NULL)
    {
      if (xQueueSendFromISR(uart_rx_queue, &uart_rx_it_byte, &higher_priority_task_woken) != pdPASS)
      {
        app_interact.uart_rx_drop_count++;
      }
    }

    (void)HAL_UART_Receive_IT(&huart1, &uart_rx_it_byte, 1U);
    portYIELD_FROM_ISR(higher_priority_task_woken);
  }
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *huart)
{
  if (huart->Instance == USART1)
  {
    (void)HAL_UART_Receive_IT(&huart1, &uart_rx_it_byte, 1U);
  }
}

static void Interact_ProcessRxByte(uint8_t rx_byte, char *line, uint32_t *line_len, app_interact_mode_t *mode, interact_input_state_t *input_state)
{
  if ((rx_byte == '\r') || (rx_byte == '\n'))
  {
    if (*line_len > 0U)
    {
      line[*line_len] = '\0';
      Interact_HandleLine(line, mode, input_state);
      *line_len = 0U;
    }
  }
  else if ((rx_byte == '\b') || (rx_byte == 0x7FU))
  {
    if (*line_len > 0U)
    {
      (*line_len)--;
    }
  }
  else if (*line_len < (INTERACT_CMD_BUFFER_SIZE - 1U))
  {
    line[*line_len] = (char)rx_byte;
    (*line_len)++;

    if ((*input_state == INTERACT_INPUT_COMMAND) && (*line_len == 3U))
    {
      line[*line_len] = '\0';
      if ((strcmp(line, "raw") == 0) || (strcmp(line, "dis") == 0) || (strcmp(line, "vol") == 0))
      {
        Interact_HandleLine(line, mode, input_state);
        *line_len = 0U;
      }
    }
    else if ((*input_state == INTERACT_INPUT_COMMAND) && ((*line_len == 4U) || (*line_len == 5U)))
    {
      line[*line_len] = '\0';
      if (Interact_ParseSetChannel(line, &selected_calibration_channel) != 0U)
      {
        Interact_HandleLine(line, mode, input_state);
        *line_len = 0U;
      }
    }
  }
}

static void Interact_HandleLine(char *line, app_interact_mode_t *mode, interact_input_state_t *input_state)
{
  char *end_ptr;
  float value;

  if (*input_state == INTERACT_INPUT_K)
  {
    value = strtof(line, &end_ptr);
    if (end_ptr == line)
    {
      Interact_SendText("invalid k\r\ninput k(cm/raw):\r\n");
      return;
    }

    app_interact.calibration[selected_calibration_channel].k_cm_per_raw = value;
    *input_state = INTERACT_INPUT_B;
    Interact_SendText("input b(cm):\r\n");
    return;
  }

  if (*input_state == INTERACT_INPUT_B)
  {
    value = strtof(line, &end_ptr);
    if (end_ptr == line)
    {
      Interact_SendText("invalid b\r\ninput b(cm):\r\n");
      return;
    }

    app_interact.calibration[selected_calibration_channel].b_cm = value;
    *input_state = INTERACT_INPUT_COMMAND;
    Interact_SendText("set ok\r\n");
    return;
  }

  if (strcmp(line, "raw") == 0)
  {
    *mode = APP_INTERACT_MODE_RAW;
    Interact_SendText("mode raw\r\n");
    Interact_SendRaw();
  }
  else if (Interact_ParseSetChannel(line, &selected_calibration_channel) != 0U)
  {
    char tx_buffer[32];

    *input_state = INTERACT_INPUT_K;
    snprintf(tx_buffer, sizeof(tx_buffer), "set ch%u\r\n", (unsigned int)selected_calibration_channel);
    Interact_SendText(tx_buffer);
    Interact_SendText("input k(cm/raw):\r\n");
  }
  else if (strcmp(line, "dis") == 0)
  {
    *mode = APP_INTERACT_MODE_DISTANCE;
    Interact_SendText("mode dis\r\n");
    Interact_SendDistance();
  }
  else if (strcmp(line, "vol") == 0)
  {
    *mode = APP_INTERACT_MODE_VOLTAGE;
    Interact_SendText("mode vol\r\n");
    Interact_SendVoltage();
  }
  else
  {
    Interact_SendText("cmd: raw | set 0..3 | dis | vol\r\n");
  }
}

static void Interact_SendRaw(void)
{
  char tx_buffer[64];
  int tx_len;

  Interact_UpdateOutputs();
  if (app_interact.adc_ready == 0U)
  {
    Interact_SendText("raw: not ready\r\n");
    return;
  }

  tx_len = snprintf(tx_buffer, sizeof(tx_buffer), "raw:%u,%u,%u,%u\r\n",
                    (unsigned int)app_interact.output.raw[0],
                    (unsigned int)app_interact.output.raw[1],
                    (unsigned int)app_interact.output.raw[2],
                    (unsigned int)app_interact.output.raw[3]);

  if ((tx_len > 0) && (tx_len < (int)sizeof(tx_buffer)))
  {
    Interact_SendBuffer((uint8_t *)tx_buffer, (uint16_t)tx_len);
  }
}

static void Interact_SendDistance(void)
{
  char tx_buffer[96];
  size_t offset = 0U;
  uint8_t append_ok = 1U;

  Interact_UpdateOutputs();
  if (app_interact.adc_ready == 0U)
  {
    Interact_SendText("dis: not ready\r\n");
    return;
  }

  append_ok = Interact_AppendText(tx_buffer, sizeof(tx_buffer), &offset, "dis:");
  for (uint32_t i = 0U; i < ADC_CHANNEL_COUNT; i++)
  {
    if ((append_ok != 0U) && (i > 0U))
    {
      append_ok = Interact_AppendText(tx_buffer, sizeof(tx_buffer), &offset, ",");
    }

    if (append_ok != 0U)
    {
      append_ok = Interact_AppendFixed3(tx_buffer, sizeof(tx_buffer), &offset, app_interact.output.dis_m[i]);
    }
  }

  if (append_ok != 0U)
  {
    append_ok = Interact_AppendText(tx_buffer, sizeof(tx_buffer), &offset, "m\r\n");
  }

  if (append_ok != 0U)
  {
    Interact_SendBuffer((uint8_t *)tx_buffer, (uint16_t)strlen(tx_buffer));
  }
  else
  {
    Interact_SendText("dis: overflow\r\n");
  }
}

static void Interact_SendVoltage(void)
{
  char tx_buffer[96];
  size_t offset = 0U;
  uint8_t append_ok = 1U;

  Interact_UpdateOutputs();
  if (app_interact.adc_ready == 0U)
  {
    Interact_SendText("vol: not ready\r\n");
    return;
  }

  append_ok = Interact_AppendText(tx_buffer, sizeof(tx_buffer), &offset, "vol:");
  for (uint32_t i = 0U; i < ADC_CHANNEL_COUNT; i++)
  {
    if ((append_ok != 0U) && (i > 0U))
    {
      append_ok = Interact_AppendText(tx_buffer, sizeof(tx_buffer), &offset, ",");
    }

    if (append_ok != 0U)
    {
      append_ok = Interact_AppendFixed3(tx_buffer, sizeof(tx_buffer), &offset, app_interact.output.vol[i]);
    }
  }

  if (append_ok != 0U)
  {
    append_ok = Interact_AppendText(tx_buffer, sizeof(tx_buffer), &offset, "V\r\n");
  }

  if (append_ok != 0U)
  {
    Interact_SendBuffer((uint8_t *)tx_buffer, (uint16_t)strlen(tx_buffer));
  }
  else
  {
    Interact_SendText("vol: overflow\r\n");
  }
}

static void Interact_SendText(const char *text)
{
  Interact_SendBuffer((const uint8_t *)text, (uint16_t)strlen(text));
}

static void Interact_SendBuffer(const uint8_t *data, uint16_t length)
{
  if (HAL_UART_Transmit(&huart1, (uint8_t *)data, length, UART_TX_TIMEOUT_MS) != HAL_OK)
  {
    app_interact.uart_tx_error_count++;
  }
}

static void Interact_UpdateOutputs(void)
{
  uint8_t ready;

  AdcData_GetSnapshot(app_interact.output.raw, &ready);
  app_interact.adc_ready = ready;

  if (ready == 0U)
  {
    return;
  }

  for (uint32_t i = 0U; i < ADC_CHANNEL_COUNT; i++)
  {
    app_interact.output.vol[i] = Interact_RawToVoltage(app_interact.output.raw[i]);
    app_interact.output.dis_m[i] = Interact_RawToDistance(app_interact.output.raw[i], i);
  }
}

static float Interact_RawToDistance(uint16_t raw, uint32_t channel)
{
  float distance_cm = (app_interact.calibration[channel].k_cm_per_raw * (float)raw) +
                      app_interact.calibration[channel].b_cm;
  return distance_cm * CM_TO_METER;
}

static float Interact_RawToVoltage(uint16_t raw)
{
  return ((float)raw * ADC_REFERENCE_VOLTAGE) / ADC_MAX_RAW_VALUE;
}

static uint8_t Interact_ParseSetChannel(const char *line, uint32_t *channel)
{
  const char *cursor = line;

  if ((cursor[0] != 's') || (cursor[1] != 'e') || (cursor[2] != 't'))
  {
    return 0U;
  }

  cursor += 3;
  while (*cursor == ' ')
  {
    cursor++;
  }

  if ((*cursor < '0') || (*cursor > '3'))
  {
    return 0U;
  }

  *channel = (uint32_t)(*cursor - '0');
  cursor++;

  while (*cursor == ' ')
  {
    cursor++;
  }

  return (*cursor == '\0') ? 1U : 0U;
}

static uint8_t Interact_AppendText(char *buffer, size_t buffer_size, size_t *offset, const char *text)
{
  int written;

  if (*offset >= buffer_size)
  {
    return 0U;
  }

  written = snprintf(&buffer[*offset], buffer_size - *offset, "%s", text);
  if ((written < 0) || ((size_t)written >= (buffer_size - *offset)))
  {
    buffer[buffer_size - 1U] = '\0';
    return 0U;
  }

  *offset += (size_t)written;
  return 1U;
}

static uint8_t Interact_AppendFixed3(char *buffer, size_t buffer_size, size_t *offset, float value)
{
  int32_t scaled;
  int32_t integer_part;
  int32_t fractional_part;
  int written;

  if (*offset >= buffer_size)
  {
    return 0U;
  }

  if ((value > 2147483.647f) || (value < -2147483.647f))
  {
    return 0U;
  }

  scaled = (int32_t)((value >= 0.0f) ? (value * 1000.0f + 0.5f) : (value * 1000.0f - 0.5f));

  if (scaled < 0)
  {
    if (Interact_AppendText(buffer, buffer_size, offset, "-") == 0U)
    {
      return 0U;
    }
    scaled = -scaled;
  }

  integer_part = scaled / 1000;
  fractional_part = scaled % 1000;
  written = snprintf(&buffer[*offset], buffer_size - *offset, "%ld.%03ld",
                     (long)integer_part,
                     (long)fractional_part);
  if ((written < 0) || ((size_t)written >= (buffer_size - *offset)))
  {
    buffer[buffer_size - 1U] = '\0';
    return 0U;
  }

  *offset += (size_t)written;
  return 1U;
}
