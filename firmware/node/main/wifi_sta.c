#include "wifi_sta.h"

#include <string.h>
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"

static const char *TAG = "wifi_sta";

/*
 * Un "event group" est un jeu de drapeaux (bits) partagé entre tâches.
 * Ici un seul bit : "la carte a une adresse IP". La tâche principale
 * s'endort sur ce bit, le gestionnaire d'événements le lève.
 */
static EventGroupHandle_t s_events;
#define CONNECTED_BIT BIT0

static volatile uint32_t s_reconnects;

/*
 * Le Wi-Fi d'ESP-IDF fonctionne par événements : le pilote nous prévient
 * (démarrage terminé, déconnexion, IP obtenue...) en appelant cette fonction.
 */
static void on_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();                       /* le pilote est prêt : on se connecte */
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(s_events, CONNECTED_BIT);
        s_reconnects++;
        ESP_LOGW(TAG, "Wi-Fi perdu (déconnexion n°%lu), nouvelle tentative",
                 (unsigned long)s_reconnects);
        esp_wifi_connect();                       /* reconnexion automatique, sans limite */
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *ev = (ip_event_got_ip_t *)data;
        ESP_LOGI(TAG, "Connecté, IP = " IPSTR, IP2STR(&ev->ip_info.ip));
        xEventGroupSetBits(s_events, CONNECTED_BIT);
    }
}

esp_err_t wifi_sta_start(void)
{
    s_events = xEventGroupCreate();

    /* Couche réseau (TCP/IP) et boucle d'événements par défaut. */
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    /* Pilote Wi-Fi avec sa configuration par défaut. */
    wifi_init_config_t init_cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init_cfg));

    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_event, NULL));

    /* Nom et mot de passe du réseau, lus dans menuconfig (sdkconfig). */
    wifi_config_t cfg = { 0 };
    strlcpy((char *)cfg.sta.ssid, CONFIG_NODE_WIFI_SSID, sizeof(cfg.sta.ssid));
    strlcpy((char *)cfg.sta.password, CONFIG_NODE_WIFI_PASSWORD, sizeof(cfg.sta.password));
    if (strlen(CONFIG_NODE_WIFI_PASSWORD) > 0) {
        cfg.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;   /* refuse les réseaux moins sûrs */
    }
    cfg.sta.pmf_cfg.capable = true;
    cfg.sta.pmf_cfg.required = false;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &cfg));
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_LOGI(TAG, "Connexion au réseau \"%s\"...", CONFIG_NODE_WIFI_SSID);
    return ESP_OK;
}

void wifi_sta_wait_connected(void)
{
    xEventGroupWaitBits(s_events, CONNECTED_BIT, pdFALSE, pdTRUE, portMAX_DELAY);
}

int wifi_sta_rssi(void)
{
    wifi_ap_record_t ap;
    if (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
        return ap.rssi;
    }
    return -100;
}

uint32_t wifi_sta_reconnect_count(void)
{
    return s_reconnects;
}
