#include "sensors.h"

#include <stdbool.h>
#include "dht.h"
#include "driver/gpio.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_attr.h"
#include "esp_check.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "sensors";

/* ------------------------------------------------------------------ */
/* PIR : détection par interruption                                    */
/* ------------------------------------------------------------------ */
/*
 * Problème rencontré pendant les tests : on ne lit les capteurs que toutes les
 * quelques secondes, et un mouvement court peut passer entre deux lectures.
 * Solution : une "interruption" (ISR). Le processeur interrompt ce qu'il fait
 * dès que la broche passe de 0 à 1 et note le mouvement dans un drapeau.
 * Ce drapeau est lu (puis remis à zéro) à la prochaine mesure.
 */
static volatile bool s_motion_latched;

static void IRAM_ATTR pir_isr(void *arg)
{
    s_motion_latched = true;       /* une ISR doit être très courte : on ne fait que ça */
}

/* ------------------------------------------------------------------ */
/* Capteur de sol : ADC                                                */
/* ------------------------------------------------------------------ */
static adc_oneshot_unit_handle_t s_adc;
static adc_channel_t s_soil_chan;

esp_err_t sensors_init(void)
{
    /* --- PIR --- */
    gpio_config_t pir_cfg = {
        .pin_bit_mask = 1ULL << CONFIG_NODE_GPIO_PIR,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,     /* niveau bas si rien n'est branché */
        .intr_type = GPIO_INTR_POSEDGE,           /* interruption sur front montant 0 -> 1 */
    };
    ESP_RETURN_ON_ERROR(gpio_config(&pir_cfg), TAG, "config GPIO PIR");
    esp_err_t err = gpio_install_isr_service(0);
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {   /* déjà installé = pas grave */
        return err;
    }
    ESP_RETURN_ON_ERROR(gpio_isr_handler_add(CONFIG_NODE_GPIO_PIR, pir_isr, NULL), TAG, "ISR PIR");

    /* --- Sol : on retrouve l'unité et le canal ADC à partir du numéro de GPIO --- */
    adc_unit_t unit;
    ESP_RETURN_ON_ERROR(adc_oneshot_io_to_channel(CONFIG_NODE_GPIO_SOIL, &unit, &s_soil_chan),
                        TAG, "ce GPIO n'a pas d'ADC");
    if (unit != ADC_UNIT_1) {
        /* L'ADC2 est perturbé quand le Wi-Fi est actif : on exige l'ADC1. */
        ESP_LOGE(TAG, "GPIO %d : choisir une broche ADC1", CONFIG_NODE_GPIO_SOIL);
        return ESP_ERR_INVALID_ARG;
    }
    adc_oneshot_unit_init_cfg_t unit_cfg = { .unit_id = ADC_UNIT_1 };
    ESP_RETURN_ON_ERROR(adc_oneshot_new_unit(&unit_cfg, &s_adc), TAG, "init ADC");
    adc_oneshot_chan_cfg_t chan_cfg = {
        .atten = ADC_ATTEN_DB_12,                 /* plage de mesure jusqu'à ~3,1 V */
        .bitwidth = ADC_BITWIDTH_DEFAULT,         /* 12 bits : valeurs de 0 à 4095 */
    };
    ESP_RETURN_ON_ERROR(adc_oneshot_config_channel(s_adc, s_soil_chan, &chan_cfg), TAG, "canal ADC");

    ESP_LOGI(TAG, "Capteurs prêts (DHT11=GPIO%d, sol=GPIO%d, PIR=GPIO%d)",
             CONFIG_NODE_GPIO_DHT, CONFIG_NODE_GPIO_SOIL, CONFIG_NODE_GPIO_PIR);
    return ESP_OK;
}

void sensors_read(sensor_sample_t *out)
{
    /* --- DHT11 : jusqu'à 3 essais, car une lecture échoue parfois (parasites Wi-Fi) --- */
    out->temperature_c = 0;
    out->humidity_pct = 0;
    out->dht_state = SENSOR_ERROR;
    for (int attempt = 0; attempt < 3; attempt++) {
        float hum = 0, temp = 0;
        esp_err_t err = dht_read_float_data(DHT_TYPE_DHT11, CONFIG_NODE_GPIO_DHT, &hum, &temp);
        if (err == ESP_OK) {
            /* Limites données par la fiche technique du DHT11 : 0-50 °C, 20-90 %. */
            if (temp < 0 || temp > 50 || hum < 20 || hum > 90) {
                out->dht_state = SENSOR_OUT_OF_RANGE;
            } else {
                out->temperature_c = temp;
                out->humidity_pct = hum;
                out->dht_state = SENSOR_OK;
            }
            break;
        }
        out->dht_state = (err == ESP_ERR_TIMEOUT) ? SENSOR_TIMEOUT : SENSOR_ERROR;
        if (attempt < 2) {
            vTaskDelay(pdMS_TO_TICKS(1100));      /* le DHT11 exige 1 s entre deux lectures */
        }
    }

    /* --- Sol : moyenne de 8 lectures pour lisser le bruit de l'ADC --- */
    int sum = 0, ok_count = 0;
    for (int i = 0; i < 8; i++) {
        int raw = 0;
        if (adc_oneshot_read(s_adc, s_soil_chan, &raw) == ESP_OK) {
            sum += raw;
            ok_count++;
        }
    }
    if (ok_count == 0) {
        out->soil_raw = -1;
        out->soil_state = SENSOR_ERROR;
    } else {
        out->soil_raw = sum / ok_count;
        /* 0 ou 4095 = tension collée à une limite : souvent un fil débranché ou en court-circuit. */
        out->soil_state = (out->soil_raw <= 0 || out->soil_raw >= 4095) ? SENSOR_OUT_OF_RANGE : SENSOR_OK;
    }

    /* --- PIR : mouvement détecté par l'interruption OU sortie encore à 1 --- */
    out->motion = (s_motion_latched || gpio_get_level(CONFIG_NODE_GPIO_PIR)) ? 1 : 0;
    s_motion_latched = false;
}

const char *sensor_state_str(sensor_state_t st)
{
    switch (st) {
    case SENSOR_OK:           return "ok";
    case SENSOR_TIMEOUT:      return "timeout";
    case SENSOR_OUT_OF_RANGE: return "out_of_range";
    default:                  return "error";
    }
}
