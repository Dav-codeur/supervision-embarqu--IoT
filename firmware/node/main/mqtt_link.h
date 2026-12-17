#pragma once
/*
 * mqtt_link : liaison MQTT vers le broker, avec tampon en cas de coupure.
 *
 * Fonctions assurées :
 *  - connexion authentifiée (utilisateur / mot de passe) ;
 *  - "testament" (LWT) : si la carte disparaît sans prévenir, le broker publie
 *    "offline" à sa place sur iot/<device_id>/status ;
 *  - numérotation des trames (boot_id + seq) et horodatage (ts) ;
 *  - tampon circulaire : tant que le broker est injoignable, les messages
 *    attendent en mémoire, puis sont renvoyés dans l'ordre à la reconnexion.
 */
#include <stdbool.h>
#include <stdint.h>
#include "cJSON.h"
#include "esp_err.h"

/* Crée le client MQTT et lance la connexion (ne bloque pas). */
esp_err_t mqtt_link_start(void);

bool mqtt_link_is_connected(void);

/* Crée un message JSON qui contient déjà device_id et boot_id. */
cJSON *mqtt_link_new_message(void);

/*
 * Envoie (ou met en tampon) le message. Ajoute seq et ts, publie sur
 * iot/<device_id>/<kind> avec QoS 1. kind = "telemetry" ou "event".
 * La fonction prend possession de msg et le libère : ne pas le réutiliser.
 */
esp_err_t mqtt_link_send(const char *kind, cJSON *msg);

/* Nombre de messages actuellement en attente dans le tampon. */
uint32_t mqtt_link_buffered(void);

/* Nombre de messages jetés parce que le tampon était plein. */
uint32_t mqtt_link_dropped(void);
