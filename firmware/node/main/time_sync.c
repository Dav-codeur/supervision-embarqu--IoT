#include "time_sync.h"

#include <stdbool.h>
#include "esp_log.h"
#include "esp_netif_sntp.h"
#include "esp_sntp.h"
#include "freertos/FreeRTOS.h"

static const char *TAG = "time_sync";
static bool s_started;

esp_err_t time_sync_wait(uint32_t timeout_ms)
{
    if (!s_started) {
        /* La configuration par défaut interroge un seul serveur et démarre tout de suite. */
        esp_sntp_config_t cfg = ESP_NETIF_SNTP_DEFAULT_CONFIG(CONFIG_NODE_NTP_SERVER);
        ESP_ERROR_CHECK(esp_netif_sntp_init(&cfg));
        s_started = true;
        ESP_LOGI(TAG, "Interrogation du serveur de temps %s", CONFIG_NODE_NTP_SERVER);
    }
    return esp_netif_sntp_sync_wait(pdMS_TO_TICKS(timeout_ms));
}
