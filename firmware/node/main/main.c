/*
 * Firmware du nœud de supervision (ESP32-S3).
 *
 * Déroulement :
 *   1. démarrer le stockage interne (NVS) et les capteurs ;
 *   2. se connecter au Wi-Fi ;
 *   3. mettre l'horloge à l'heure (SNTP) : indispensable pour les horodatages ;
 *   4. se connecter au broker MQTT ;
 *   5. lancer une tâche qui, toutes les N secondes, lit les capteurs et publie
 *      une trame JSON de télémétrie.
 * Les badges RFID, eux, déclenchent l'envoi d'un événement dès qu'ils sont lus.
 */
#include <stdio.h>

#include "cJSON.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"

#include "mqtt_link.h"
#include "rfid.h"
#include "sensors.h"
#include "time_sync.h"
#include "wifi_sta.h"

static const char *TAG = "node";

/* Appelée par le module RFID à chaque badge : on publie un événement. */
static void on_rfid_uid(const char *uid)
{
    cJSON *msg = mqtt_link_new_message();
    if (!msg) {
        return;
    }
    cJSON_AddStringToObject(msg, "event_type", "rfid_scan");
    cJSON *data = cJSON_AddObjectToObject(msg, "data");
    cJSON_AddStringToObject(data, "badge_uid", uid);
    /* L'ESP32 envoie seulement l'UID : c'est le backend qui décide s'il est autorisé. */
    mqtt_link_send("event", msg);
}

/* Ajoute une valeur numérique, ou null si le capteur n'est pas en état "ok". */
static void add_value(cJSON *obj, const char *key, double value, bool valid)
{
    if (valid) {
        cJSON_AddNumberToObject(obj, key, value);
    } else {
        cJSON_AddNullToObject(obj, key);
    }
}

/*
 * Tâche FreeRTOS d'échantillonnage. Une tâche est un "mini-programme" qui tourne
 * en parallèle des autres ; FreeRTOS partage le processeur entre elles.
 */
static void sampling_task(void *arg)
{
    TickType_t last_wake = xTaskGetTickCount();

    for (;;) {
        sensor_sample_t s;
        sensors_read(&s);

        cJSON *msg = mqtt_link_new_message();
        if (msg) {
            cJSON_AddNumberToObject(msg, "uptime_s", (double)(esp_timer_get_time() / 1000000));
            cJSON_AddNumberToObject(msg, "rssi_dbm", wifi_sta_rssi());
            cJSON_AddNumberToObject(msg, "free_heap", (double)esp_get_free_heap_size());

            cJSON *sensors = cJSON_AddObjectToObject(msg, "sensors");
            add_value(sensors, "temperature_c", s.temperature_c, s.dht_state == SENSOR_OK);
            add_value(sensors, "humidity_pct", s.humidity_pct, s.dht_state == SENSOR_OK);
            add_value(sensors, "soil_raw", s.soil_raw, s.soil_raw >= 0);
            cJSON_AddNumberToObject(sensors, "motion", s.motion);

            cJSON *status = cJSON_AddObjectToObject(msg, "sensor_status");
            cJSON_AddStringToObject(status, "dht11", sensor_state_str(s.dht_state));
            cJSON_AddStringToObject(status, "soil", sensor_state_str(s.soil_state));
            cJSON_AddStringToObject(status, "pir", "ok");
            if (rfid_status()) {
                cJSON_AddStringToObject(status, "rfid", rfid_status());
            }

            mqtt_link_send("telemetry", msg);
        }

        char t_txt[16] = "--", h_txt[16] = "--";
        if (s.dht_state == SENSOR_OK) {
            snprintf(t_txt, sizeof(t_txt), "%.0f C", s.temperature_c);
            snprintf(h_txt, sizeof(h_txt), "%.0f %%", s.humidity_pct);
        }
        ESP_LOGI(TAG, "T=%s  H=%s (dht11:%s)  sol=%d  mvt=%d  | mqtt=%s  tampon=%lu  perdus=%lu  heap=%lu",
                 t_txt, h_txt, sensor_state_str(s.dht_state), s.soil_raw, s.motion,
                 mqtt_link_is_connected() ? "ok" : "HORS LIGNE",
                 (unsigned long)mqtt_link_buffered(), (unsigned long)mqtt_link_dropped(),
                 (unsigned long)esp_get_free_heap_size());
        /* vTaskDelayUntil garde une période régulière, même si la lecture a pris du temps. */
        vTaskDelayUntil(&last_wake, pdMS_TO_TICKS(CONFIG_NODE_SAMPLE_PERIOD_S * 1000));
    }
}

void app_main(void)
{
    /* 1. NVS : petite mémoire en flash dont le Wi-Fi a besoin pour ses réglages. */
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    ESP_ERROR_CHECK(sensors_init());

    /* 2. Wi-Fi */
    ESP_ERROR_CHECK(wifi_sta_start());
    wifi_sta_wait_connected();

    /* 3. Heure : on n'envoie rien tant que l'horloge n'est pas correcte. */
    while (time_sync_wait(15000) != ESP_OK) {
        ESP_LOGW(TAG, "Heure pas encore synchronisée, nouvel essai...");
    }
    ESP_LOGI(TAG, "Heure synchronisée");

    /* 4. MQTT */
    ESP_ERROR_CHECK(mqtt_link_start());

    /* 5. RFID (sans effet tant qu'il est désactivé dans menuconfig) */
    if (rfid_init(on_rfid_uid) != ESP_OK) {
        ESP_LOGW(TAG, "RFID non disponible, le reste du firmware continue");
    }

    /* 6. Échantillonnage périodique */
    xTaskCreate(sampling_task, "sampling", 8192, NULL, 5, NULL);
}
