#include "mqtt_link.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "esp_log.h"
#include "esp_random.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "mqtt_client.h"

static const char *TAG = "mqtt_link";

#define SLOTS CONFIG_NODE_BUFFER_SLOTS

/* ------------------------------------------------------------------ */
/* Tampon circulaire                                                   */
/* ------------------------------------------------------------------ */
/*
 * Un tampon circulaire est un tableau utilisé comme une file d'attente :
 *  - s_head = indice du plus ancien message ;
 *  - s_count = nombre de messages stockés ;
 *  - on ajoute à la "queue" (head + count), on retire à la tête.
 * Quand il est plein, on jette le plus ancien : mieux vaut perdre une vieille
 * mesure que bloquer la carte ou épuiser la mémoire.
 */
typedef struct {
    char *topic;
    char *payload;
} slot_t;

static slot_t s_ring[SLOTS];
static int s_head;
static int s_count;
static uint32_t s_dropped;

/* ------------------------------------------------------------------ */
/* État du module                                                      */
/* ------------------------------------------------------------------ */
static esp_mqtt_client_handle_t s_client;
static volatile bool s_connected;
static SemaphoreHandle_t s_lock;       /* mutex : protège le tampon et le compteur seq */
static uint32_t s_boot_id;             /* tiré au hasard à chaque démarrage */
static uint32_t s_next_seq;            /* repart de 0 à chaque démarrage */
static char s_status_topic[96];

/* Ajoute un message au tampon (prend possession de payload). Appelé verrou pris. */
static void ring_push(const char *topic, char *payload)
{
    if (s_count == SLOTS) {                                   /* plein : on jette le plus ancien */
        free(s_ring[s_head].topic);
        free(s_ring[s_head].payload);
        s_head = (s_head + 1) % SLOTS;
        s_count--;
        s_dropped++;
    }
    int tail = (s_head + s_count) % SLOTS;
    char *topic_copy = strdup(topic);
    if (!topic_copy) {
        free(payload);
        s_dropped++;
        return;
    }
    s_ring[tail].topic = topic_copy;
    s_ring[tail].payload = payload;
    s_count++;
}

/* Renvoie les messages en attente, du plus ancien au plus récent. Verrou pris. */
static void flush_locked(void)
{
    while (s_count > 0 && s_connected) {
        slot_t *s = &s_ring[s_head];
        int id = esp_mqtt_client_publish(s_client, s->topic, s->payload, 0, 1, 0);
        if (id < 0) {
            break;                                            /* échec : on réessaiera plus tard */
        }
        free(s->topic);
        free(s->payload);
        s_head = (s_head + 1) % SLOTS;
        s_count--;
    }
}

/* ------------------------------------------------------------------ */
/* Événements MQTT                                                     */
/* ------------------------------------------------------------------ */
static void on_mqtt_event(void *args, esp_event_base_t base, int32_t id, void *data)
{
    switch ((esp_mqtt_event_id_t)id) {
    case MQTT_EVENT_CONNECTED:
        ESP_LOGI(TAG, "Connecté au broker");
        s_connected = true;
        /* "online" en retain : tout nouvel abonné connaît tout de suite l'état de la carte. */
        esp_mqtt_client_publish(s_client, s_status_topic, "online", 0, 1, 1);
        break;
    case MQTT_EVENT_DISCONNECTED:
        ESP_LOGW(TAG, "Déconnecté du broker : les messages iront dans le tampon");
        s_connected = false;
        break;
    case MQTT_EVENT_ERROR:
        ESP_LOGW(TAG, "Erreur MQTT");
        break;
    default:
        break;
    }
}

/* ------------------------------------------------------------------ */
/* API publique                                                        */
/* ------------------------------------------------------------------ */
esp_err_t mqtt_link_start(void)
{
    s_lock = xSemaphoreCreateMutex();
    s_boot_id = esp_random();
    snprintf(s_status_topic, sizeof(s_status_topic), "iot/%s/status", CONFIG_NODE_DEVICE_ID);

    esp_mqtt_client_config_t cfg = {
        .broker.address.uri = CONFIG_NODE_MQTT_URI,
        .credentials.username = CONFIG_NODE_MQTT_USER,
        .credentials.client_id = CONFIG_NODE_DEVICE_ID,
        .credentials.authentication.password = CONFIG_NODE_MQTT_PASSWORD,
        /* Testament : publié par le broker si la carte disparaît sans se déconnecter. */
        .session.last_will.topic = s_status_topic,
        .session.last_will.msg = "offline",
        .session.last_will.msg_len = 0,          /* 0 = longueur calculée sur le texte */
        .session.last_will.qos = 1,
        .session.last_will.retain = 1,
        .session.keepalive = 30,                 /* le broker déclare la carte morte après ~45 s */
        .network.reconnect_timeout_ms = 5000,
        .network.timeout_ms = 10000,
    };

    s_client = esp_mqtt_client_init(&cfg);
    if (!s_client) {
        return ESP_FAIL;
    }
    ESP_ERROR_CHECK(esp_mqtt_client_register_event(s_client, ESP_EVENT_ANY_ID, on_mqtt_event, NULL));
    ESP_LOGI(TAG, "boot_id = %lu, broker = %s", (unsigned long)s_boot_id, CONFIG_NODE_MQTT_URI);
    return esp_mqtt_client_start(s_client);
}

bool mqtt_link_is_connected(void)
{
    return s_connected;
}

cJSON *mqtt_link_new_message(void)
{
    cJSON *msg = cJSON_CreateObject();
    if (!msg) {
        return NULL;
    }
    cJSON_AddStringToObject(msg, "device_id", CONFIG_NODE_DEVICE_ID);
    cJSON_AddNumberToObject(msg, "boot_id", (double)s_boot_id);
    return msg;
}

esp_err_t mqtt_link_send(const char *kind, cJSON *msg)
{
    if (!msg || !kind) {
        cJSON_Delete(msg);
        return ESP_ERR_INVALID_ARG;
    }

    /*
     * Tout se passe sous mutex : l'attribution du numéro seq, la publication et
     * le tampon. Ainsi deux tâches (échantillonnage et RFID) ne peuvent pas
     * envoyer leurs trames dans le désordre.
     */
    xSemaphoreTake(s_lock, portMAX_DELAY);

    cJSON_AddNumberToObject(msg, "seq", (double)s_next_seq++);
    cJSON_AddNumberToObject(msg, "ts", (double)time(NULL));
    char *payload = cJSON_PrintUnformatted(msg);
    cJSON_Delete(msg);
    if (!payload) {
        xSemaphoreGive(s_lock);
        return ESP_ERR_NO_MEM;
    }

    char topic[96];
    snprintf(topic, sizeof(topic), "iot/%s/%s", CONFIG_NODE_DEVICE_ID, kind);

    if (s_connected) {
        flush_locked();                         /* d'abord les anciens messages, pour garder l'ordre */
    }

    if (s_connected && s_count == 0) {
        /* QoS 1 : le broker accuse réception, la bibliothèque renvoie si besoin. */
        int id = esp_mqtt_client_publish(s_client, topic, payload, 0, 1, 0);
        if (id >= 0) {
            free(payload);                      /* la bibliothèque en a fait sa propre copie */
        } else {
            ring_push(topic, payload);
        }
    } else {
        ring_push(topic, payload);              /* hors ligne (ou file non vide) : on met de côté */
    }

    xSemaphoreGive(s_lock);
    return ESP_OK;
}

uint32_t mqtt_link_buffered(void)
{
    return (uint32_t)s_count;
}

uint32_t mqtt_link_dropped(void)
{
    return s_dropped;
}
