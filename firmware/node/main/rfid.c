#include "rfid.h"

#include <stdio.h>
#include <string.h>
#include "esp_log.h"
#include "esp_timer.h"

static const char *TAG = "rfid";

static rfid_uid_cb_t s_cb;
static const char *s_status;                 /* NULL = désactivé */
static char s_last_uid[32];
static int64_t s_last_us;

#define DEBOUNCE_US (3 * 1000 * 1000LL)      /* 3 s */

void rfid_uid_to_string(const uint8_t *uid, size_t len, char *out, size_t out_len)
{
    size_t pos = 0;
    out[0] = '\0';
    for (size_t i = 0; i < len && pos + 3 < out_len; i++) {
        pos += snprintf(out + pos, out_len - pos, i ? ":%02X" : "%02X", uid[i]);
    }
}

void rfid_notify_uid(const char *uid)
{
    /*
     * Anti-rebond : un badge laissé devant le lecteur est lu en boucle. On
     * ignore le même UID s'il revient moins de 3 secondes après.
     */
    int64_t now = esp_timer_get_time();
    if (strcmp(uid, s_last_uid) == 0 && (now - s_last_us) < DEBOUNCE_US) {
        return;
    }
    strlcpy(s_last_uid, uid, sizeof(s_last_uid));
    s_last_us = now;
    ESP_LOGI(TAG, "Badge lu : %s", uid);
    if (s_cb) {
        s_cb(uid);
    }
}

esp_err_t rfid_init(rfid_uid_cb_t cb)
{
    s_cb = cb;

#if CONFIG_NODE_RFID_ENABLED
    /*
     * ========================= À COMPLÉTER =========================
     * Colle ici l'initialisation de ton exemple RC522 qui fonctionne
     * (création du lecteur, broches SPI, enregistrement du gestionnaire
     * d'événements, démarrage). Broches du projet :
     *   SDA/SS = GPIO 10, SCK = GPIO 12, MOSI = GPIO 11, MISO = GPIO 13,
     *   RST = GPIO 9, contrôleur SPI2_HOST.
     * Dans ton gestionnaire d'événements, quand un badge est détecté :
     *   char uid[32];
     *   rfid_uid_to_string(octets_uid, nombre_octets, uid, sizeof(uid));
     *   rfid_notify_uid(uid);
     * Pense aussi à ajouter la dépendance dans main/idf_component.yml.
     * Quand l'initialisation réussit, mets s_status = "ok".
     * ================================================================
     */
    ESP_LOGW(TAG, "RFID activé dans menuconfig mais le code du lecteur n'est pas encore intégré");
    s_status = "error";
    return ESP_ERR_NOT_SUPPORTED;
#else
    ESP_LOGI(TAG, "RFID désactivé (menuconfig > Node configuration)");
    s_status = NULL;
    return ESP_OK;
#endif
}

const char *rfid_status(void)
{
    return s_status;
}
