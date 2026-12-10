/*
 * Test de câblage ESP32-S3 (ESP-IDF v5.x)
 * Lit le PIR (GPIO 6) et le capteur d'humidité du sol HW-390 (GPIO 5, ADC1_CH4).
 * Le DHT11 (GPIO 4) est optionnel : mettre USE_DHT11 à 1 après avoir ajouté
 * le composant : idf.py add-dependency "esp-idf-lib/dht"
 */
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_log.h"

#define USE_DHT11 0

#if USE_DHT11
#include "dht.h"
#endif

#define TAG "TEST"
#define PIR_GPIO 6
#define DHT_GPIO 4
#define SOIL_CHANNEL ADC_CHANNEL_4 /* GPIO 5 sur ESP32-S3 */

void app_main(void)
{
    gpio_config_t pir_cfg = {
        .pin_bit_mask = 1ULL << PIR_GPIO,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    gpio_config(&pir_cfg);

    adc_oneshot_unit_handle_t adc;
    adc_oneshot_unit_init_cfg_t unit_cfg = { .unit_id = ADC_UNIT_1 };
    ESP_ERROR_CHECK(adc_oneshot_new_unit(&unit_cfg, &adc));
    adc_oneshot_chan_cfg_t chan_cfg = {
        .atten = ADC_ATTEN_DB_12,
        .bitwidth = ADC_BITWIDTH_DEFAULT,
    };
    ESP_ERROR_CHECK(adc_oneshot_config_channel(adc, SOIL_CHANNEL, &chan_cfg));

    while (1) {
        int motion = gpio_get_level(PIR_GPIO);
        int soil_raw = 0;
        adc_oneshot_read(adc, SOIL_CHANNEL, &soil_raw);
        ESP_LOGI(TAG, "PIR=%d  sol_raw=%d", motion, soil_raw);

#if USE_DHT11
        float hum = 0, temp = 0;
        esp_err_t err = dht_read_float_data(DHT_TYPE_DHT11, DHT_GPIO, &hum, &temp);
        if (err == ESP_OK) {
            ESP_LOGI(TAG, "DHT11: %.0f C, %.0f %%", temp, hum);
        } else {
            ESP_LOGW(TAG, "DHT11 erreur: %s", esp_err_to_name(err));
        }
#endif
        vTaskDelay(pdMS_TO_TICKS(2000));
    }
}
